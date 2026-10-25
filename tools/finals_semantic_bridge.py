# finals_semantic_bridge.py — finals wrapper around the existing semantic bridge.
#
# This file deliberately reuses tools/semantic_bridge.py for DeepSeek intent
# parsing and Product Agent forwarding. It only adds durable user preferences
# in front of that stable path. Device-changing actions still go through the
# Product Agent authorization gate and Gateway admission checks.

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from demo.preference_memory import PreferenceMemory, PreferenceSnapshot, default_store_path
from tools import semantic_bridge as base


WRITE_MARKERS = ("记住", "我喜欢", "我的偏好")
APPLY_MARKERS = ("按我的习惯来", "按我的偏好来", "照我的习惯来", "照我的偏好来", "按平时来")
QUERY_MARKERS = ("我的习惯是什么", "我的偏好是什么", "你还记得我的习惯", "你记得我的偏好")


def _normalize(text: str) -> str:
    return re.sub(r"[\s，。！？,.!?]+", "", text).strip()


def parse_preference_updates(text: str) -> dict[str, str]:
    """Extract only the bounded preference keys supported by PreferenceMemory.

    This parser is intentionally deterministic. DeepSeek is not allowed to
    invent a preference key or silently convert a preference into a command.
    """
    normalized = _normalize(text)
    updates: dict[str, str] = {}

    temperature = re.search(r"(?<!\d)(1[6-9]|2\d|3[0-2])(?:\.([0-9]))?(?:度|℃|°C)", text, re.IGNORECASE)
    if temperature:
        value = temperature.group(1)
        decimal = temperature.group(2)
        updates["preferred_temperature"] = f"{value}{'.' + decimal if decimal else ''} °C"

    if any(token in normalized for token in ("灯", "灯光", "照明")):
        if any(token in normalized for token in ("自动", "AUTO", "auto")):
            updates["preferred_light_mode"] = "AUTO"
        elif any(token in normalized for token in ("远程", "手动", "REMOTE", "remote")):
            updates["preferred_light_mode"] = "REMOTE"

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
        "preferred_curtain_position": snapshot.preferred_curtain_position,
    }


def describe_preferences(snapshot: PreferenceSnapshot) -> str:
    parts: list[str] = []
    if snapshot.preferred_light_mode:
        parts.append("自动灯光 开启" if snapshot.preferred_light_mode == "AUTO" else "自动灯光 关闭")
    if snapshot.preferred_temperature:
        parts.append(f"温度 {snapshot.preferred_temperature}")
    if snapshot.preferred_curtain_position:
        parts.append(f"窗帘 {snapshot.preferred_curtain_position}")
    return "、".join(parts) if parts else "暂未保存任何空间偏好"


def local_memory_task(body: dict, detail: str, snapshot: PreferenceSnapshot) -> tuple[int, str]:
    task = {
        "request_id": str(body.get("request_id", "")),
        "device_id": str(body.get("device_id", "")),
        "status": "SUCCESS",
        "detail": detail,
        "outcome": "Completed",
        "snapshot": None,
        "memory_hit": True,
        "preferences": preference_dict(snapshot),
    }
    return 200, json.dumps(task, ensure_ascii=False)


def attach_memory_context(status: int, raw: str, snapshot: PreferenceSnapshot) -> tuple[int, str]:
    try:
        task = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return status, raw
    if not isinstance(task, dict):
        return status, raw
    task["memory_hit"] = True
    task["preferences"] = preference_dict(snapshot)
    prefix = f"[Memory] 命中偏好：{describe_preferences(snapshot)}。"
    detail = str(task.get("detail", ""))
    task["detail"] = prefix + (" " + detail if detail else "")
    return status, json.dumps(task, ensure_ascii=False)


class FinalsAgentProxy(base.AgentProxy):
    """Conversation/LLM gateway in front of Product Agent.

    The LLM may recognize intent and choose spoken wording, but it never owns a
    Gateway/device command path. Physical actions still pass through Product
    Agent authorization, Planner, Tool and readback verification.
    """

    def __init__(
        self,
        base_url: str,
        deepseek: base.DeepSeekClient,
        token: str,
        preference_memory: PreferenceMemory,
    ) -> None:
        super().__init__(base_url, deepseek, token)
        self.preference_memory = preference_memory
        self._pending_text: dict[str, str] = {}
        self._pending_lock = threading.Lock()

    def _remember_pending(self, request_id: str, text: str) -> None:
        if not request_id:
            return
        with self._pending_lock:
            self._pending_text[request_id] = text

    def _pending_for(self, request_id: str) -> str:
        with self._pending_lock:
            return self._pending_text.get(request_id, "")

    def _forget_pending(self, request_id: str) -> None:
        if not request_id:
            return
        with self._pending_lock:
            self._pending_text.pop(request_id, None)

    @staticmethod
    def _fallback_speech(task: dict) -> str:
        detail = str(task.get("detail", "")).strip()
        if detail:
            return detail[:180]
        status = str(task.get("status", "")).strip()
        if status == "SUCCESS":
            return "已经处理好了。"
        if status in {"FAILED", "UNKNOWN"}:
            return "这次操作没有得到可确认的结果。"
        return "我已经收到结果。"

    def _decorate_speech(self, status: int, raw: str, user_text: str) -> tuple[int, str]:
        try:
            task = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return status, raw
        if not isinstance(task, dict):
            return status, raw

        task_status = str(task.get("status", ""))
        request_id = str(task.get("request_id", ""))
        if task_status == "PENDING_AUTHORIZATION":
            # Latency-critical protocol speech is fixed and can be prefetched.
            task["speech"] = "这个操作需要确认，要执行吗？"
            task["speech_preset"] = "confirm"
            self._remember_pending(request_id, user_text)
            return status, json.dumps(task, ensure_ascii=False)

        should_ask_llm = task.get("snapshot") is not None or task_status in {"FAILED", "UNKNOWN", "NEEDS_INPUT"}
        if should_ask_llm and user_text:
            try:
                speech = self.deepseek.compose_reply(user_text, task)
                task["speech"] = speech
                task["speech_preset"] = None
            except Exception:
                task["speech"] = self._fallback_speech(task)
                task["speech_preset"] = None
        else:
            task["speech"] = self._fallback_speech(task)
            task["speech_preset"] = None
        return status, json.dumps(task, ensure_ascii=False)

    def authorize(self, body: dict) -> tuple[int, str]:
        request_id = str(body.get("request_id", "")).strip()
        user_text = self._pending_for(request_id)
        status, raw = super().authorize(body)
        decorated = self._decorate_speech(status, raw, user_text)
        try:
            payload = json.loads(decorated[1])
            if isinstance(payload, dict) and str(payload.get("status", "")) != "PENDING_AUTHORIZATION":
                self._forget_pending(request_id)
        except (json.JSONDecodeError, TypeError):
            pass
        return decorated

    def submit_request(self, body: dict) -> tuple[int, str]:
        text = str(body.get("text", "")).strip()
        mode = classify_preference_text(text)

        if mode == "write":
            updates = parse_preference_updates(text)
            if not updates:
                status, raw = local_memory_task(
                    body,
                    "检测到偏好记忆请求，但没有识别到可安全保存的自动灯光偏好或 16–32℃温度。",
                    self.preference_memory.snapshot(),
                )
                return self._decorate_speech(status, raw, text)
            for key, value in updates.items():
                self.preference_memory.set(key, value)
            snapshot = self.preference_memory.snapshot()
            status, raw = local_memory_task(
                body,
                f"已保存空间偏好：{describe_preferences(snapshot)}。",
                snapshot,
            )
            return self._decorate_speech(status, raw, text)

        if mode == "query":
            snapshot = self.preference_memory.snapshot()
            status, raw = local_memory_task(
                body,
                f"当前记住的空间偏好：{describe_preferences(snapshot)}。",
                snapshot,
            )
            return self._decorate_speech(status, raw, text)

        if mode == "apply":
            snapshot = self.preference_memory.snapshot()
            light_mode = snapshot.preferred_light_mode
            if light_mode in ("AUTO", "REMOTE"):
                # "自动灯光" is Agent-level autonomy. Do not switch the physical
                # device to control_mode=AUTO: that would make the local device
                # rule authoritative and bypass the Agent autonomy loop.
                enabled = light_mode == "AUTO"
                status, raw = self.set_autonomy(enabled)
                try:
                    autonomy_status = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    autonomy_status = None
                if 200 <= status < 300 and isinstance(autonomy_status, dict):
                    detail = (
                        "已按偏好启用 Agent 自动灯光。后续 PIR 事件由 AutonomySupervisor "
                        "重新读取新鲜快照，再经 Planner/Tool 决策。"
                        if enabled
                        else "已按偏好关闭 Agent 自动灯光；设备状态仍可查询，人工设备动作仍走授权链。"
                    )
                    task = {
                        "request_id": str(body.get("request_id", "")),
                        "device_id": str(body.get("device_id", "")).strip() or "room_node_01",
                        "status": "SUCCESS",
                        "detail": detail,
                        "outcome": "Completed",
                        "snapshot": None,
                        "memory_hit": True,
                        "preferences": preference_dict(snapshot),
                        "autonomy_status": autonomy_status,
                    }
                    return self._decorate_speech(status, json.dumps(task, ensure_ascii=False), text)
                return self._decorate_speech(*attach_memory_context(status, raw, snapshot), text)
            status, raw = local_memory_task(
                body,
                "已读取偏好，但当前没有可执行的自动灯光偏好；温度偏好仍保留为记忆，不伪造未注册温控动作。",
                snapshot,
            )
            return self._decorate_speech(status, raw, text)

        status, raw = super().submit_request(body)
        return self._decorate_speech(status, raw, text)
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Finals LLM gateway with durable preferences")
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
    base.BridgeHandler.proxy = FinalsAgentProxy(
        args.agent_base,
        base.DeepSeekClient(**ds),
        token,
        memory,
    )
    server = base.ThreadingHTTPServer(("0.0.0.0", args.port), base.BridgeHandler)
    print(
        f"FINALS_LLM_GATEWAY_READY port={args.port} agent={args.agent_base} "
        f"model={ds['model']} preference_store={args.preference_store}",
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
