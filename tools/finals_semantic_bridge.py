# finals_semantic_bridge.py — finals wrapper around the existing semantic bridge.
#
# This file deliberately reuses tools/semantic_bridge.py for ordinary natural
# language requests, while freezing the small set of contest-critical phrases so
# they do not depend on an external LLM classification round trip.
#
# Device-changing actions still go through the Product Agent authorization gate
# and Gateway admission checks.  CodeArts is PLAN_ONLY: no coding, cloud write,
# flashing or physical-device action is started by the finals trigger.

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from demo.plan_only import render_plan_only_prompt
from demo.preference_memory import PreferenceMemory, PreferenceSnapshot, default_store_path
from tools import semantic_bridge as base


WRITE_MARKERS = ("记住", "我喜欢", "我的偏好")
APPLY_MARKERS = (
    "按我的习惯来",
    "按我的偏好来",
    "照我的习惯来",
    "照我的偏好来",
    "按平时来",
    "我马上回家",
    "我快回家了",
)
QUERY_MARKERS = ("我的习惯是什么", "我的偏好是什么", "你还记得我的习惯", "你记得我的偏好")
STATUS_MARKERS = ("现在屋里什么状态", "屋里什么状态", "现在家里什么状态", "家里现在什么状态")

# Written only when the ignored local preference store is empty.  A later user
# update wins and is never overwritten by restart.
DEFAULT_FINALS_PREFERENCES = {
    "preferred_light_mode": "AUTO",
    "preferred_light_brightness": "65%",
    "preferred_curtain_position": "OPEN",
    "preferred_temperature": "26 °C",
}


def _normalize(text: str) -> str:
    return re.sub(r"[\s，。！？,.!?]+", "", text).strip()


def parse_preference_updates(text: str) -> dict[str, str]:
    """Extract only bounded preference keys supported by PreferenceMemory."""
    normalized = _normalize(text)
    updates: dict[str, str] = {}

    temperature = re.search(r"(?<!\d)(1[6-9]|2\d|3[0-2])(?:\.([0-9]))?(?:度|℃|°C)", text, re.IGNORECASE)
    if temperature:
        value = temperature.group(1)
        decimal = temperature.group(2)
        updates["preferred_temperature"] = f"{value}{'.' + decimal if decimal else ''} °C"

    brightness = re.search(
        r"(?:亮度|灯光|灯)[^\d%]{0,8}(100|[1-9]?\d)\s*%",
        text,
        re.IGNORECASE,
    )
    if brightness:
        updates["preferred_light_brightness"] = f"{int(brightness.group(1))}%"

    if any(token in normalized for token in ("灯", "灯光", "照明")):
        if any(token in normalized for token in ("自动", "AUTO", "auto")):
            updates["preferred_light_mode"] = "AUTO"
        elif any(token in normalized for token in ("远程", "手动", "REMOTE", "remote")):
            updates["preferred_light_mode"] = "REMOTE"

    if "窗帘" in normalized:
        if any(token in normalized for token in ("半开", "一半", "半拉")):
            updates["preferred_curtain_position"] = "HALF"
        elif any(token in normalized for token in ("拉开", "打开", "全开", "开着")):
            updates["preferred_curtain_position"] = "OPEN"
        elif any(token in normalized for token in ("拉上", "关上", "关闭", "全关", "关着")):
            updates["preferred_curtain_position"] = "CLOSED"

    return updates


def classify_preference_text(text: str) -> str | None:
    normalized = _normalize(text)
    if any(_normalize(marker) in normalized for marker in APPLY_MARKERS):
        return "apply"
    if any(_normalize(marker) in normalized for marker in QUERY_MARKERS):
        return "query"
    if any(_normalize(marker) in normalized for marker in WRITE_MARKERS):
        return "write"
    return None


def preference_dict(snapshot: PreferenceSnapshot) -> dict[str, str | None]:
    return {
        "preferred_temperature": snapshot.preferred_temperature,
        "preferred_light_mode": snapshot.preferred_light_mode,
        "preferred_light_brightness": snapshot.preferred_light_brightness,
        "preferred_curtain_position": snapshot.preferred_curtain_position,
    }


def _curtain_label(value: str | None) -> str | None:
    return {"OPEN": "打开", "CLOSED": "关闭", "HALF": "半开"}.get(value or "")


def describe_preferences(snapshot: PreferenceSnapshot) -> str:
    parts: list[str] = []
    if snapshot.preferred_light_mode:
        parts.append(f"灯光模式 {snapshot.preferred_light_mode}")
    if snapshot.preferred_light_brightness:
        parts.append(f"灯光亮度 {snapshot.preferred_light_brightness}")
    if snapshot.preferred_curtain_position:
        parts.append(f"窗帘 {_curtain_label(snapshot.preferred_curtain_position) or snapshot.preferred_curtain_position}")
    if snapshot.preferred_temperature:
        parts.append(f"空调温度 {snapshot.preferred_temperature}")
    return "、".join(parts) if parts else "暂未保存任何空间偏好"


def seed_default_preferences(memory: PreferenceMemory) -> PreferenceSnapshot:
    if memory.is_empty():
        return memory.set_many(dict(DEFAULT_FINALS_PREFERENCES))
    return memory.snapshot()


def local_task(body: dict, detail: str, **extra: object) -> tuple[int, str]:
    task: dict[str, object] = {
        "request_id": str(body.get("request_id", "")),
        "device_id": str(body.get("device_id", "")),
        "status": "SUCCESS",
        "detail": detail,
        "outcome": "Completed",
        "snapshot": None,
    }
    task.update(extra)
    return 200, json.dumps(task, ensure_ascii=False)


def local_memory_task(body: dict, detail: str, snapshot: PreferenceSnapshot) -> tuple[int, str]:
    return local_task(
        body,
        detail,
        memory_hit=True,
        preferences=preference_dict(snapshot),
    )


def attach_memory_context(
    status: int,
    raw: str,
    snapshot: PreferenceSnapshot,
    *,
    spoken_detail: str,
    applied: list[str],
    deferred: list[str],
) -> tuple[int, str]:
    try:
        task = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return status, raw
    if not isinstance(task, dict):
        return status, raw
    task["memory_hit"] = True
    task["preferences"] = preference_dict(snapshot)
    task["memory_applied"] = applied
    task["memory_deferred"] = deferred
    task["detail"] = spoken_detail
    return status, json.dumps(task, ensure_ascii=False)


def build_preference_application(snapshot: PreferenceSnapshot) -> tuple[list[str], list[str]]:
    """Split remembered goals into executable and not-yet-registered capabilities."""
    applied: list[str] = []
    deferred: list[str] = []
    if snapshot.preferred_light_mode in ("AUTO", "REMOTE"):
        applied.append(f"灯光模式 {snapshot.preferred_light_mode}")
    if snapshot.preferred_light_brightness:
        deferred.append(f"灯光亮度 {snapshot.preferred_light_brightness}")
    if snapshot.preferred_curtain_position:
        deferred.append(f"窗帘 {_curtain_label(snapshot.preferred_curtain_position) or snapshot.preferred_curtain_position}")
    if snapshot.preferred_temperature:
        deferred.append(f"空调温度 {snapshot.preferred_temperature}")
    return applied, deferred


def _decode_snapshot(raw: str, expected_device: str) -> dict:
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get("device_id") != expected_device:
        raise ValueError("snapshot identity mismatch")
    snapshot = payload.get("snapshot")
    if not isinstance(snapshot, dict):
        raise ValueError("snapshot missing")
    gateway = snapshot.get("gateway")
    device = snapshot.get("device")
    if not isinstance(gateway, dict) or not isinstance(device, dict):
        raise ValueError("snapshot shape invalid")
    availability = str(gateway.get("availability", "UNKNOWN"))
    if availability != "ONLINE":
        raise ValueError(f"{expected_device} is {availability}")
    return snapshot


def _fmt_number(value: object, digits: int = 1) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "未知"
    return f"{number:.{digits}f}"


def launch_codearts_cli_plan(body: dict, device_type: str) -> tuple[int, str]:
    """Create a PLAN_ONLY prompt and start the validated CodeArts CLI launcher."""
    original = str(body.get("text", "")).strip()
    try:
        prompt = render_plan_only_prompt(original)
    except ValueError:
        prompt = render_plan_only_prompt(f"我想增加一个{device_type}设备")

    prompt_file = base.LOCAL_ROOT / "demo" / "finals-codearts-plan-only.md"
    prompt_file.parent.mkdir(parents=True, exist_ok=True)
    prompt_file.write_text(prompt, encoding="utf-8")
    launcher = REPO_ROOT / "demo" / "codearts_plan_cli.ps1"
    if not launcher.is_file():
        return 500, json.dumps(
            {"ok": False, "code": "CODEARTS_LAUNCHER_MISSING", "message": "CodeArts CLI launcher missing"},
            ensure_ascii=False,
        )

    command = [
        "pwsh",
        "-NoProfile",
        "-File",
        str(launcher),
        "-PromptFile",
        str(prompt_file),
        "-WorkDir",
        str(REPO_ROOT),
    ]
    try:
        subprocess.Popen(
            command,
            cwd=str(REPO_ROOT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        return 500, json.dumps(
            {"ok": False, "code": "CODEARTS_START_FAILED", "message": type(exc).__name__},
            ensure_ascii=False,
        )

    return local_task(
        body,
        "正在启动码道",
        codearts_started=True,
        codearts_mode="PLAN_ONLY",
        codearts_transport="CLI",
        requested_device=device_type,
    )


class FinalsAgentProxy(base.AgentProxy):
    """Stable semantic bridge plus frozen finals phrases and durable preferences."""

    def __init__(
        self,
        base_url: str,
        deepseek: base.DeepSeekClient,
        token: str,
        preference_memory: PreferenceMemory,
    ) -> None:
        super().__init__(base_url, deepseek, token)
        self.preference_memory = preference_memory
        self._memory_contexts: dict[str, tuple[PreferenceSnapshot, str, list[str], list[str]]] = {}

    def _room_summary(self, body: dict) -> tuple[int, str]:
        try:
            room_status, room_raw = self.snapshot("room_node_01")
            env_status, env_raw = self.snapshot("env_node_01")
            if room_status != 200 or env_status != 200:
                raise ValueError(f"snapshot http room={room_status} env={env_status}")
            room = _decode_snapshot(room_raw, "room_node_01")
            env = _decode_snapshot(env_raw, "env_node_01")
            room_device = room["device"]
            env_device = env["device"]
            sensors = room_device.get("sensors", {})
            actuators = room_device.get("actuators", {})
            light = actuators.get("light", {}).get("reported", {}).get("power", "UNKNOWN")
            motion = bool(sensors.get("motion_detected", False))
            bright = bool(sensors.get("is_bright", False))
            env_sensors = env_device.get("sensors", {})
            temperature = _fmt_number(env_sensors.get("temperature"))
            humidity = _fmt_number(env_sensors.get("humidity"))
            detail = (
                f"现在屋里温度{temperature}度，湿度{humidity}%，"
                f"环境{'明亮' if bright else '偏暗'}，"
                f"当前{'检测到人体活动' if motion else '没有检测到人体活动'}，"
                f"灯{'开着' if str(light).upper() == 'ON' else '关着'}，"
                f"灯光控制模式是{room_device.get('control_mode', '未知')}。"
            )
            return local_task(body, detail, live_snapshot=True)
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            return local_task(body, f"当前设备状态还没有全部同步好，我暂时不能给出可靠结论。{type(exc).__name__}")

    def _memory_reply(
        self,
        snapshot: PreferenceSnapshot,
        applied: list[str],
        deferred: list[str],
    ) -> str:
        if applied:
            text = f"欢迎回家。我已经按你的习惯执行{'、'.join(applied)}。"
        else:
            text = "欢迎回家。我已经载入你的空间习惯。"
        if deferred:
            text += f" {'、'.join(deferred)}也已作为目标载入；对应设备接入后再由 Agent 下发。"
        return text

    def _attach_pending_memory(self, request_id: str, status: int, raw: str) -> tuple[int, str]:
        context = self._memory_contexts.get(request_id)
        if context is None:
            return status, raw
        snapshot, detail, applied, deferred = context
        wrapped_status, wrapped_raw = attach_memory_context(
            status,
            raw,
            snapshot,
            spoken_detail=detail,
            applied=applied,
            deferred=deferred,
        )
        try:
            task = json.loads(raw)
            state = str(task.get("status", "")) if isinstance(task, dict) else ""
        except (json.JSONDecodeError, TypeError):
            state = ""
        if state in {"SUCCESS", "FAILED", "NEEDS_INPUT", "DENIED"}:
            self._memory_contexts.pop(request_id, None)
        return wrapped_status, wrapped_raw

    def authorize(self, body: dict) -> tuple[int, str]:
        status, raw = super().authorize(body)
        return self._attach_pending_memory(str(body.get("request_id", "")), status, raw)

    def tasks(self, request_id: str) -> tuple[int, str]:
        status, raw = super().tasks(request_id)
        return self._attach_pending_memory(request_id, status, raw)

    def submit_request(self, body: dict) -> tuple[int, str]:
        text = str(body.get("text", "")).strip()
        normalized = _normalize(text)

        # Contest-critical phrases use deterministic paths for latency and repeatability.
        if normalized in {_normalize(value) for value in STATUS_MARKERS}:
            return self._room_summary(body)

        if normalized in {"把灯打开", "开灯", "帮我开灯", "打开灯"}:
            return self._proxy_request(body, "room_node_01", "开灯")

        if "空气质量传感器" in normalized and any(token in normalized for token in ("接进系统", "接入系统", "帮我接", "新增")):
            return launch_codearts_cli_plan(body, "空气质量传感器")

        mode = classify_preference_text(text)
        if mode == "write":
            updates = parse_preference_updates(text)
            if not updates:
                return local_memory_task(
                    body,
                    "检测到偏好记忆请求，但没有识别到可安全保存的灯光模式、灯光亮度、16到32度空调温度或窗帘位置。",
                    self.preference_memory.snapshot(),
                )
            snapshot = self.preference_memory.set_many(updates)
            return local_memory_task(body, f"记住了：{describe_preferences(snapshot)}。", snapshot)

        if mode == "query":
            snapshot = self.preference_memory.snapshot()
            return local_memory_task(body, f"我记得你的习惯：{describe_preferences(snapshot)}。", snapshot)

        if mode == "apply":
            snapshot = self.preference_memory.snapshot()
            applied, deferred = build_preference_application(snapshot)
            detail = self._memory_reply(snapshot, applied, deferred)
            light_mode = snapshot.preferred_light_mode
            if light_mode in ("AUTO", "REMOTE"):
                status, raw = self._proxy_request(
                    body,
                    str(body.get("device_id", "")).strip() or "room_node_01",
                    f"切换到 {light_mode} 模式",
                )
                request_id = str(body.get("request_id", ""))
                if request_id:
                    self._memory_contexts[request_id] = (snapshot, detail, applied, deferred)
                return attach_memory_context(
                    status,
                    raw,
                    snapshot,
                    spoken_detail=detail,
                    applied=applied,
                    deferred=deferred,
                )
            if deferred:
                return local_memory_task(body, detail, snapshot)
            return local_memory_task(body, "当前还没有保存可执行的空间偏好。", snapshot)

        return super().submit_request(body)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Finals Product Agent semantic bridge with durable preferences")
    parser.add_argument("--port", type=int, default=8795)
    parser.add_argument("--agent-base", default=os.getenv("JBG_AGENT_BASE_URL", base.DEFAULT_AGENT_BASE))
    parser.add_argument("--agent-token", default=os.getenv("JBG_AGENT_API_TOKEN", ""))
    parser.add_argument("--preference-store", default=os.getenv("JBG_PREFERENCE_STORE", str(default_store_path())))
    args = parser.parse_args(argv)

    ds = base.load_deepseek_config()
    token = args.agent_token or (
        json.loads((base.LOCAL_ROOT / "chain-tokens.json").read_text(encoding="utf-8")).get("agent_api_token", "")
    )
    if not token:
        print("error: agent token missing (set --agent-token or JBG_AGENT_API_TOKEN)", flush=True)
        return 1

    memory = PreferenceMemory(Path(args.preference_store))
    snapshot = seed_default_preferences(memory)
    base.BridgeHandler.proxy = FinalsAgentProxy(
        args.agent_base,
        base.DeepSeekClient(**ds),
        token,
        memory,
    )
    server = base.ThreadingHTTPServer(("0.0.0.0", args.port), base.BridgeHandler)
    print(
        f"FINALS_SEMANTIC_BRIDGE_READY port={args.port} agent={args.agent_base} "
        f"model={ds['model']} preference_store={args.preference_store} "
        f"preferences={json.dumps(preference_dict(snapshot), ensure_ascii=False)}",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
