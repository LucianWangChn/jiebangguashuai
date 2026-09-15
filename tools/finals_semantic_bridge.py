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

    if "窗帘" in normalized:
        percent = re.search(r"(\d{1,3})\s*%", text)
        if percent:
            position = min(100, max(0, int(percent.group(1))))
            updates["preferred_curtain_position"] = f"{position}%"
        elif any(token in normalized for token in ("半开", "一半", "半遮")):
            updates["preferred_curtain_position"] = "50%"
        elif any(token in normalized for token in ("全开", "打开")):
            updates["preferred_curtain_position"] = "100%"
        elif any(token in normalized for token in ("全关", "关上", "关闭")):
            updates["preferred_curtain_position"] = "0%"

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
        parts.append(f"灯光模式 {snapshot.preferred_light_mode}")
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
    """Stable semantic bridge plus durable, bounded user preferences."""

    def __init__(
        self,
        base_url: str,
        deepseek: base.DeepSeekClient,
        token: str,
        preference_memory: PreferenceMemory,
    ) -> None:
        super().__init__(base_url, deepseek, token)
        self.preference_memory = preference_memory

    def submit_request(self, body: dict) -> tuple[int, str]:
        text = str(body.get("text", "")).strip()
        mode = classify_preference_text(text)

        if mode == "write":
            updates = parse_preference_updates(text)
            if not updates:
                return local_memory_task(
                    body,
                    "检测到偏好记忆请求，但没有识别到可安全保存的灯光模式、16–32℃温度或窗帘位置。",
                    self.preference_memory.snapshot(),
                )
            for key, value in updates.items():
                self.preference_memory.set(key, value)
            snapshot = self.preference_memory.snapshot()
            return local_memory_task(
                body,
                f"已保存空间偏好：{describe_preferences(snapshot)}。",
                snapshot,
            )

        if mode == "query":
            snapshot = self.preference_memory.snapshot()
            return local_memory_task(
                body,
                f"当前记住的空间偏好：{describe_preferences(snapshot)}。",
                snapshot,
            )

        if mode == "apply":
            snapshot = self.preference_memory.snapshot()
            light_mode = snapshot.preferred_light_mode
            if light_mode in ("AUTO", "REMOTE"):
                canonical = f"切换到 {light_mode} 模式"
                status, raw = self._proxy_request(
                    body,
                    str(body.get("device_id", "")).strip() or "room_node_01",
                    canonical,
                )
                return attach_memory_context(status, raw, snapshot)
            return local_memory_task(
                body,
                "已读取偏好，但当前没有可执行的灯光模式偏好；温度/窗帘偏好仍保留为记忆，不伪造未注册设备动作。",
                snapshot,
            )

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
    base.BridgeHandler.proxy = FinalsAgentProxy(
        args.agent_base,
        base.DeepSeekClient(**ds),
        token,
        memory,
    )
    server = base.ThreadingHTTPServer(("0.0.0.0", args.port), base.BridgeHandler)
    print(
        f"FINALS_SEMANTIC_BRIDGE_READY port={args.port} agent={args.agent_base} "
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
