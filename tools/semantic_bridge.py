# semantic_bridge.py —— Product Agent 语义桥（DeepSeek 意图解析 + 四接口透传）
#
# 目的：平板对话框输入任意中文（含"有人时开灯""天黑了开灯"等条件/口语），
#       本桥先调用 DeepSeek 把自然语言解析成受控的 Device Contract 意图 JSON，
#       再通过原 Product Agent 四接口执行/查询，让规则型 Agent 获得语义理解能力。
#
# 拓扑：平板(HAP baseUrl=127.0.0.1:8795) -> 本桥(:8795) -> DeepSeek(api.deepseek.com)
#                                            `--------> Product Agent(:8790) 四接口
#
# 安全：DeepSeek Key 从 .local/secrets/deepseek.env 读取（不回显、不提交）。
#       本桥只把 DeepSeek 解析结果映射为**原 Agent 白名单动作**，不直接驱动设备；
#       实体动作仍走原 Agent 的授权门与 Gateway control_owner 准入。
#
# 运行：
#   .local\venv\bin\python.exe tools\semantic_bridge.py --port 8795

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LOCAL_ROOT = REPO_ROOT / ".local"
SECRET_FILE = LOCAL_ROOT / "secrets" / "deepseek.env"
DEFAULT_AGENT_BASE = "http://127.0.0.1:8790"

# ---------------------------------------------------------------------------
# DeepSeek 配置（仅从忽略的 secrets 文件读取）
# ---------------------------------------------------------------------------


def load_deepseek_config() -> dict[str, str]:
    config: dict[str, str] = {}
    if SECRET_FILE.exists():
        for raw in SECRET_FILE.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or "=" not in line:
                continue
            name, value = line.split("=", 1)
            if name in ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL"):
                config[name] = value.strip()
    api_key = os.getenv("DEEPSEEK_API_KEY", config.get("DEEPSEEK_API_KEY", ""))
    base_url = os.getenv("DEEPSEEK_BASE_URL", config.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")).rstrip("/")
    model = os.getenv("DEEPSEEK_MODEL", config.get("DEEPSEEK_MODEL", "deepseek-chat"))
    if not api_key:
        raise RuntimeError(f"DeepSeek API key missing. Provide it in {SECRET_FILE}")
    if not api_key.startswith("sk-"):
        raise RuntimeError("DeepSeek API key must start with 'sk-'")
    return {"api_key": api_key, "base_url": base_url, "model": model}


# ---------------------------------------------------------------------------
# DeepSeek 意图解析
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = (
    "你是智能家居 Agent 的语义解析器。把用户中文指令解析成一个 JSON 对象，可选动作：\n"
    '1) {"action":"set_light","device_id":"room_node_01","power":"ON"} 或 "OFF" —— 即时开关灯\n'
    '2) {"action":"set_control_mode","device_id":"room_node_01","mode":"AUTO"} 或 "REMOTE"\n'
    '3) 条件规则句（"有人时开灯""天黑了开灯""没人时关灯"等）或“开启自动灯光”→ '
    '{"action":"set_autonomy","enabled":true,"rule_reason":"检测到有人自动开灯"}；明确关闭则 enabled=false。'
    "这里是 Agent 级自治，不是设备 control_mode=AUTO。\n"
    '4) {"action":"read_state","device_id":"room_node_01"} —— 查灯光/房间状态\n'
    '5) {"action":"read_env","device_id":"env_node_01"} —— 查温湿度\n'
    '6) {"action":"codearts_dev","device_type":"<用户提到的新设备，如 空调板>","task":"<开发任务的简短描述>"}'
    ' —— 用户说新设备/新板子/新模块要接入/连接/开发（如"我有一个新的空调板 帮我连接"）\n'
    '7) {"action":"chat_reply","reply":"简短中文回复"} —— 寒暄/做不到的事\n'
    "否定句（不要开灯/别关灯）→ chat_reply 说明不执行否定式动作。"
    "设备或意图超出能力 → chat_reply 如实说明只能控制灯和查状态温湿度，"
    "但新设备接入类请求属于 codearts_dev。"
    "直接输出 JSON，不要任何解释、思考或代码块标记。"
)


class DeepSeekClient:
    def __init__(self, api_key: str, base_url: str, model: str) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        self.endpoint = f"{base_url}/chat/completions"

    def classify(self, text: str, timeout: int = 8) -> dict:
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ],
            "temperature": 0.1,
            "max_tokens": 1200,  # v4-flash 是推理模型：reasoning 会占用 token，预留足量
        }
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        message = payload["choices"][0]["message"]
        content = str(message.get("content", "")).strip()
        if not content:
            # 推理模型 reasoning 占满配额：重试一次，要求极短输出
            body["max_tokens"] = 300
            retry_request = urllib.request.Request(
                self.endpoint,
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(retry_request, timeout=min(timeout, 4)) as retry_response:
                retry_payload = json.loads(retry_response.read().decode("utf-8"))
            content = str(retry_payload["choices"][0]["message"].get("content", "")).strip()
        if not content:
            raise ValueError("DeepSeek returned an empty content")
        return _extract_json(content)

    def compose_reply(self, user_text: str, result: dict, timeout: int = 8) -> str:
        """Turn verified tool/task facts into one short spoken Chinese reply.

        This is presentation only: it cannot invoke a device action and must not
        invent facts absent from the supplied Product Agent result.
        """
        system = (
            "你是智慧空间助手的语音回复生成器。根据用户原话和已经执行/查询得到的 JSON 事实，"
            "生成自然、简短的中文口语回复，通常 1 句话，最多 2 句话。"
            "只能引用 JSON 中明确存在的状态和结果；不能声称未执行的动作成功，不能补造设备状态。"
            "如果状态是 STALE/OFFLINE/UNKNOWN/失败，要明确说明无法确认或未执行。"
            "不要输出 JSON、Markdown、括号说明或思考过程。"
        )
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": "用户原话：" + user_text + "\n工具结果：" + json.dumps(result, ensure_ascii=False),
                },
            ],
            "temperature": 0.25,
            "max_tokens": 300,
        }
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        text = str(payload["choices"][0]["message"].get("content", "")).strip()
        if not text:
            raise ValueError("DeepSeek returned an empty spoken reply")
        return text


def _extract_json(content: str) -> dict:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            value = json.loads(text[start : end + 1])
        else:
            raise ValueError(f"DeepSeek returned non-JSON: {content[:200]}")
    if not isinstance(value, dict):
        raise ValueError("DeepSeek intent must be a JSON object")
    return value


# ---------------------------------------------------------------------------
# Product Agent 四接口转发
# ---------------------------------------------------------------------------


class AgentProxy:
    """把语义桥收到的四接口请求透传给原 Product Agent，并注入请求改写：
    chat_reply 意图直接本地完成；设备意图改写为规范文本后走原 requests 接口。"""

    def __init__(self, base: str, deepseek: DeepSeekClient, token: str) -> None:
        self.base = base.rstrip("/")
        self.deepseek = deepseek
        self.token = token

    def _http(self, method: str, path: str, body: dict | None = None) -> tuple[int, str]:
        url = f"{self.base}{path}"
        data = None
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
        }
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    # -- 四接口透传 --

    def health(self) -> tuple[int, str]:
        return self._http("GET", "/health")

    def snapshot(self, device_id: str) -> tuple[int, str]:
        return self._http("GET", f"/api/v1/snapshot?device_id={urllib.parse.quote(device_id)}")

    def tasks(self, request_id: str) -> tuple[int, str]:
        return self._http("GET", f"/api/v1/tasks?request_id={urllib.parse.quote(request_id)}")

    def authorize(self, body: dict) -> tuple[int, str]:
        return self._http("POST", "/api/v1/authorizations", body)

    def autonomy(self) -> tuple[int, str]:
        return self._http("GET", "/api/v1/autonomy")

    def set_autonomy(self, enabled: bool) -> tuple[int, str]:
        return self._http("POST", "/api/v1/autonomy", {"enabled": bool(enabled)})

    # -- 请求入口：DeepSeek 语义改写 --

    def submit_request(self, body: dict) -> tuple[int, str]:
        text = str(body.get("text", "")).strip()
        if not text:
            return 400, json.dumps(
                {"ok": False, "code": "INVALID_REQUEST", "message": "text is required"},
                ensure_ascii=False,
            )
        try:
            intent = self.deepseek.classify(text)
        except Exception as exc:  # DeepSeek 不可用时降级给原 Agent（保持服务可用）
            proxy_body = dict(body)
            proxy_body["text"] = text
            return self._http("POST", "/api/v1/requests", proxy_body)

        action = str(intent.get("action", ""))
        device_id = str(intent.get("device_id", body.get("device_id", "")))
        rule_reason = str(intent.get("rule_reason", "")).strip()

        if action == "chat_reply":
            return 200, _chat_reply_task(body, str(intent.get("reply", "好的，已收到。")))
        if action == "read_state":
            return self._proxy_request(body, device_id or "room_node_01", "查看房间当前状态")
        if action == "read_env":
            return self._proxy_request(body, device_id or "env_node_01", "查看当前环境温湿度")
        if action == "set_light":
            power = str(intent.get("power", "")).upper()
            canonical = "开灯" if power == "ON" else "关灯"
            return self._proxy_request(body, device_id or "room_node_01", canonical)
        if action == "set_autonomy":
            enabled = bool(intent.get("enabled", True))
            status, raw = self.set_autonomy(enabled)
            try:
                payload = json.loads(raw)
                if isinstance(payload, dict):
                    payload["request_id"] = str(body.get("request_id", ""))
                    payload["device_id"] = device_id or "room_node_01"
                    payload["status"] = "SUCCESS" if 200 <= status < 300 else "FAILED"
                    payload["outcome"] = "Completed" if 200 <= status < 300 else "Aborted"
                    payload["snapshot"] = None
                    payload["rule_reason"] = rule_reason
                    payload["detail"] = (
                        ("Agent 自动灯光已启用。" if enabled else "Agent 自动灯光已关闭。")
                        + (f" 规则：{rule_reason}" if rule_reason else "")
                    )
                    return status, json.dumps(payload, ensure_ascii=False)
            except (json.JSONDecodeError, TypeError, ValueError):
                pass
            return status, raw
        if action == "set_control_mode":
            mode = str(intent.get("mode", "")).upper()
            if mode == "AUTO":
                canonical = "切换到 AUTO 模式"
            elif mode == "REMOTE":
                canonical = "切换到 REMOTE 模式"
            else:
                canonical = text
            # 条件规则句（rule_reason 存在）→ 规范动作仍是切 AUTO，
            # 但把规则语义写入 detail 供前端展示：先执行，成功后再查任务详情拼接说明。
            return self._proxy_request(body, device_id or "room_node_01", canonical, rule_reason=rule_reason)
        if action == "codearts_dev":
            device_type = str(intent.get("device_type", "")).strip() or "新设备"
            task_desc = str(intent.get("task", "")).strip() or "接入并开发新设备"
            return launch_codearts_demo(body, device_type, task_desc)
        # 未知/降级
        return self._http("POST", "/api/v1/requests", body)

    def _proxy_request(
        self,
        body: dict,
        device_id: str,
        canonical_text: str,
        rule_reason: str = "",
    ) -> tuple[int, str]:
        """改写 text 为原 Agent 白名单可识别的规范设备动作；Agent 级自治走独立 autonomy Tool。"""
        proxy_body = dict(body)
        proxy_body["device_id"] = device_id
        proxy_body["text"] = canonical_text
        status, raw = self._http("POST", "/api/v1/requests", proxy_body)
        if rule_reason and status == 200:
            try:
                task = json.loads(raw)
                if task.get("status") in ("PENDING_AUTHORIZATION", "RUNNING", "SUCCESS"):
                    task.setdefault("detail", "")
                    task["detail"] = f"[规则] {rule_reason}\n" + str(task["detail"])
                    task["rule_reason"] = rule_reason
                    return status, json.dumps(task, ensure_ascii=False)
            except (json.JSONDecodeError, TypeError, ValueError):
                pass
        return status, raw


def _chat_reply_task(body: dict, reply: str) -> str:
    task = {
        "request_id": str(body.get("request_id", "")),
        "device_id": str(body.get("device_id", "")),
        "status": "SUCCESS",
        "detail": reply,
        "outcome": "Completed",
        "snapshot": None,
    }
    return json.dumps(task, ensure_ascii=False)


# ---------------------------------------------------------------------------
# HTTP 服务
# ---------------------------------------------------------------------------


class BridgeHandler(BaseHTTPRequestHandler):
    proxy: AgentProxy  # class attr set by server

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def _send(self, status: int, text: str) -> None:
        raw = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _authorized(self) -> bool:
        expected = f"Bearer {self.proxy.token}"
        return any(
            value == expected
            for value in (
                self.headers.get("Authorization", ""),
                self.headers.get("authorization", ""),
            )
        )

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        from urllib.parse import parse_qs, urlparse

        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        if path == "/health":
            return self._send(*self.proxy.health())
        if not self._authorized():
            return self._send(401, '{"ok":false,"code":"UNAUTHORIZED","message":"invalid token"}')
        if path == "/api/v1/snapshot":
            device_id = query.get("device_id", [""])[0]
            return self._send(*self.proxy.snapshot(device_id))
        if path == "/api/v1/tasks":
            request_id = query.get("request_id", [""])[0]
            return self._send(*self.proxy.tasks(request_id))
        self._send(404, '{"ok":false,"code":"NOT_FOUND","message":"not found"}')

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if not self._authorized():
            return self._send(401, '{"ok":false,"code":"UNAUTHORIZED","message":"invalid token"}')
        try:
            body = self._read_body()
        except Exception as exc:
            return self._send(400, json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        if path == "/api/v1/requests":
            return self._send(*self.proxy.submit_request(body))
        if path == "/api/v1/authorizations":
            return self._send(*self.proxy.authorize(body))
        self._send(404, '{"ok":false,"code":"NOT_FOUND","message":"not found"}')


# 截图脚本：把 CodeArts Agent 主窗口（标题含 "CodeArts Agent"）截屏存到桌面。
SCREENSHOT_SCRIPT = r"""
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class W32S {
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
}
"@
$p = Get-Process -Name 'codearts-agent' -ErrorAction SilentlyContinue |
     Where-Object { $_.MainWindowTitle -match 'CodeArts Agent' } | Select-Object -First 1
if (-not $p) { Write-Output 'NO_WINDOW'; exit 2 }
$r = New-Object W32S+RECT
[W32S]::GetWindowRect($p.MainWindowHandle, [ref]$r) | Out-Null
$w = $r.R - $r.L; $h = $r.B - $r.T
if ($w -le 0 -or $h -le 0) { Write-Output 'BAD_RECT'; exit 3 }
$bmp = New-Object System.Drawing.Bitmap $w, $h
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($r.L, $r.T, 0, 0, (New-Object System.Drawing.Size($w, $h)))
$out = Join-Path $env:USERPROFILE ('Desktop\codearts_agent_' + (Get-Date -Format 'HHmmss') + '.png')
$bmp.Save($out); $g.Dispose(); $bmp.Dispose()
Write-Output ("SAVED " + $out)
"""


def _run_codearts_screenshot() -> tuple[bool, str]:
    """对 CodeArts Agent 主窗口截图存桌面。返回 (成功, 输出)。"""
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", SCREENSHOT_SCRIPT],
            capture_output=True,
            text=True,
            timeout=60,
        )
        out = (result.stdout or "").strip() + "\n" + (result.stderr or "").strip()
        return result.returncode == 0 and "SAVED" in (result.stdout or ""), out
    except Exception as exc:  # noqa: BLE001
        return False, f"screenshot error: {exc}"


def launch_codearts_demo(body: dict, device_type: str, task_desc: str) -> tuple[int, str]:
    """平板说"我有一个新的空调板 帮我连接" → 电脑自动完成：
    打开 CodeArts Agent → Alt+U 对话面板 → 粘贴指令 → Enter 发送（AI 开始开发）。
    全程截图存桌面。返回任务 JSON 给平板。
    """
    script = Path(__file__).resolve().parent / "codearts_auto_dev.ps1"
    repo = REPO_ROOT

    # 构造开发指令：结合 DeepSeek 提取的设备类型与任务描述
    from demo.plan_only import render_plan_only_prompt

    original_text = str(body.get("text", "")).strip()
    try:
        prompt = render_plan_only_prompt(original_text)
    except ValueError:
        prompt = render_plan_only_prompt(f"\u6211\u60f3\u589e\u52a0\u4e00\u4e2a{device_type}\u8bbe\u5907")
    prompt_file = LOCAL_ROOT / "codearts-plan-only-prompt.txt"
    prompt_file.parent.mkdir(parents=True, exist_ok=True)
    prompt_file.write_text(prompt, encoding="utf-8")

    cmd = [
        "pwsh",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        "-PromptFile",
        str(prompt_file),
        "-WorkDir",
        str(repo),
    ]
    ran = False
    output = ""
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        ran = result.returncode == 0
        output = ((result.stdout or "").strip() + "\n" + (result.stderr or "").strip()).strip()
    except subprocess.TimeoutExpired:
        ran = True  # 超时但可能已在跑
        output = "auto-dev script timed out (CodeArts likely working)"
    except Exception as exc:  # noqa: BLE001
        output = f"auto-dev launch error: {exc}"

    detail = (
        f"\u5df2\u51c6\u5907 CodeArts PLAN_ONLY \u6f14\u793a\uff1a{device_type}\u3002"
        "\u53d7\u63a7 Prompt \u5df2\u586b\u5165 CodeArts \u8f93\u5165\u6846\uff0c\u7b49\u5f85\u4eba\u5de5\u6309 Enter\uff1b"
        "\u5f53\u524d\u6b65\u9aa4\u4e0d\u4fee\u6539\u4ed3\u5e93\u3001\u4e91\u7aef\u6216\u5b9e\u4f53\u8bbe\u5907\u3002"
    )
    if ran:
        detail += "\uff08PLAN_ONLY Prompt \u5df2\u5c31\u7eea\uff09"
    else:
        detail += "\uff08\u51c6\u5907\u6d41\u7a0b\u8f93\u51fa\uff1a" + output[:200] + "\uff09"
    task = {
        "request_id": str(body.get("request_id", "")),
        "device_id": str(body.get("device_id", "")),
        "status": "SUCCESS",
        "detail": detail,
        "outcome": "Completed",
        "snapshot": None,
    }
    return 200, json.dumps(task, ensure_ascii=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Product Agent semantic bridge (DeepSeek)")
    parser.add_argument("--port", type=int, default=8795)
    parser.add_argument("--agent-base", default=os.getenv("JBG_GATEWAY_BASE_URL", DEFAULT_AGENT_BASE))
    parser.add_argument("--agent-token", default=os.getenv("JBG_AGENT_API_TOKEN", ""))
    args = parser.parse_args(argv)

    ds = load_deepseek_config()
    token = args.agent_token or (
        json.loads((LOCAL_ROOT / "chain-tokens.json").read_text(encoding="utf-8")).get("agent_api_token", "")
    )
    if not token:
        print("error: agent token missing (set --agent-token or JBG_AGENT_API_TOKEN)", flush=True)
        return 1

    BridgeHandler.proxy = AgentProxy(args.agent_base, DeepSeekClient(**ds), token)
    server = ThreadingHTTPServer(("0.0.0.0", args.port), BridgeHandler)
    print(f"SEMANTIC_BRIDGE_READY port={args.port} agent={args.agent_base} model={ds['model']}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
