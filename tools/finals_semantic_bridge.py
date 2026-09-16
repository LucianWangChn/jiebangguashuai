# finals_semantic_bridge.py — finals wrapper around the existing semantic bridge.
#
# This file deliberately reuses tools/semantic_bridge.py for DeepSeek intent
# parsing and Product Agent forwarding. It adds durable, bounded user habits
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

# Finals profile: written only when the ignored local preference store is empty.
# It gives the demo a stable long-term-memory starting point without pretending
# unsupported devices already exist in the Product Agent device contract.
DEFAULT_FINALS_PREFERENCES = {
    "preferred_light_mode": "AUTO",
    "preferred_light_brightness": "65%",
    "preferred_curtain_position": "OPEN",
    "preferred_temperature": "26 °C",
}


def _normalize(text: str) -> str:
    return re.sub(r"[\s，。！？,.!?]+", "", text).strip()


def parse_preference_updates(text: str) -> dict[str, str]:
    """Extract only bounded preference keys supported by PreferenceMemory.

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
    """Preload the finals habit profile once, without overwriting later edits."""
    if memory.is_empty():
        return memory.set_many(dict(DEFAULT_FINALS_PREFERENCES))
    return memory.snapshot()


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


def attach_memory_context(
    status: int,
    raw: str,
    snapshot: PreferenceSnapshot,
    *,
    spoken_detail: str | None = None,
    applied: list[str] | None = None,
    deferred: list[str] | None = None,
) -> tuple[int, str]:
    try:
        task = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return status, raw
    if not isinstance(task, dict):
        return status, raw
    task["memory_hit"] = True
    task["preferences"] = preference_dict(snapshot)
    task["memory_applied"] = applied or []
    task["memory_deferred"] = deferred or []
    if spoken_detail:
        task["detail"] = spoken_detail
    else:
        prefix = f"[Memory] 命中偏好：{describe_preferences(snapshot)}。"
        detail = str(task.get("detail", ""))
        task["detail"] = prefix + (" " + detail if detail else "")
    return status, json.dumps(task, ensure_ascii=False)


def build_preference_application(snapshot: PreferenceSnapshot) -> tuple[list[str], list[str]]:
    """Describe what the current registered Product Agent can really apply.

    The present device contract exposes light power/control-mode but not a
    dimming command, curtain actuator, or air-conditioner setpoint. Those
    remembered values therefore remain explicit deferred intents instead of
    being faked as successful hardware actions.
    """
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


def install_codearts_auto_submit_adapter() -> None:
    """Make the finals response match the auto-Enter PLAN_ONLY launcher.

    The base bridge owns the CodeArts launch path. The finals wrapper keeps that
    implementation but replaces the stale user-facing message that previously
    said a human still had to press Enter. The PLAN_ONLY safety boundary stays
    unchanged: submission starts planning, not coding/flashing/cloud writes.
    """
    if getattr(base, "_finals_codearts_auto_submit", False):
        return
    original = base.launch_codearts_demo

    def launch(body: dict, device_type: str, task_desc: str) -> tuple[int, str]:
        status, raw = original(body, device_type, task_desc)
        try:
            task = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return status, raw
        if isinstance(task, dict) and status == 200:
            task["detail"] = (
                f"已把{device_type}接入需求自动提交给码道，正在执行受控 PLAN_ONLY 工程规划。"
                "当前步骤只分析需求、跨层影响和验收计划，不修改仓库、不写云端、不烧录设备。"
            )
            task["codearts_auto_enter"] = True
            task["codearts_mode"] = "PLAN_ONLY"
            return status, json.dumps(task, ensure_ascii=False)
        return status, raw

    base.launch_codearts_demo = launch
    setattr(base, "_finals_codearts_auto_submit", True)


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
                    "检测到偏好记忆请求，但没有识别到可安全保存的灯光模式、灯光亮度、16–32℃空调温度或窗帘位置。",
                    self.preference_memory.snapshot(),
                )
            snapshot = self.preference_memory.set_many(updates)
            return local_memory_task(
                body,
                f"记住了：{describe_preferences(snapshot)}。",
                snapshot,
            )

        if mode == "query":
            snapshot = self.preference_memory.snapshot()
            return local_memory_task(
                body,
                f"我记得你的习惯：{describe_preferences(snapshot)}。",
                snapshot,
            )

        if mode == "apply":
            snapshot = self.preference_memory.snapshot()
            applied, deferred = build_preference_application(snapshot)
            light_mode = snapshot.preferred_light_mode
            if light_mode in ("AUTO", "REMOTE"):
                canonical = f"切换到 {light_mode} 模式"
                status, raw = self._proxy_request(
                    body,
                    str(body.get("device_id", "")).strip() or "room_node_01",
                    canonical,
                )
                detail = f"已按你的习惯执行{'、'.join(applied)}。"
                if deferred:
                    detail += f" 同时载入{'、'.join(deferred)}偏好；对应设备接入后再由 Agent 下发。"
                return attach_memory_context(
                    status,
                    raw,
                    snapshot,
                    spoken_detail=detail,
                    applied=applied,
                    deferred=deferred,
                )
            if deferred:
                return local_memory_task(
                    body,
                    f"已载入你的习惯：{'、'.join(deferred)}；当前没有已注册且可安全执行的对应设备动作。",
                    snapshot,
                )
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
    install_codearts_auto_submit_adapter()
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
