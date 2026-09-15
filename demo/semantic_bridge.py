"""Fail-closed natural-language bridge for the XiaoXing demo.

This module is deliberately pure: it classifies text and emits a small result
for the caller. It never opens a socket, starts CodeArts, persists preferences,
or constructs a device command. Product Agent remains the only command path.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from enum import Enum


class BridgeKind(str, Enum):
    AGENT_REQUEST = "AGENT_REQUEST"
    CLARIFICATION = "CLARIFICATION"
    PREFERENCE = "PREFERENCE"
    CODEARTS_PLAN = "CODEARTS_PLAN"


@dataclass(frozen=True)
class BridgeResult:
    kind: BridgeKind
    original_text: str
    canonical_text: str | None
    user_message: str


def _normalized(text: str) -> str:
    return re.sub(r"[\s，。！？,.!?]+", "", text).strip()


def submit_natural_language(text: str) -> BridgeResult:
    """Safely classify one transcript from voice, typing, or mock input.

    ``AGENT_REQUEST`` is intentionally limited to wording already accepted by
    the Product Agent. All other cases stay local and require a later, explicit
    workflow; no fuzzy phrase is silently promoted to ``开灯``.
    """
    original_text = text.strip()
    normalized = _normalized(text)
    if not normalized:
        return BridgeResult(
            BridgeKind.CLARIFICATION, original_text, None, "没有收到有效文字，请再说一次。"
        )

    if "增加" in normalized and any(token in normalized for token in ("传感器", "设备", "能力")):
        return BridgeResult(
            BridgeKind.CODEARTS_PLAN,
            original_text,
            None,
            "已识别为工程规划请求；仅生成 PLAN_ONLY 方案，不修改云端或设备。",
        )

    if any(token in normalized for token in ("记住", "我喜欢", "按我的习惯", "我的习惯")):
        return BridgeResult(
            BridgeKind.PREFERENCE,
            original_text,
            None,
            "已识别为偏好请求，等待 PreferenceMemory 确认和保存。",
        )

    # Negation wins over any following command-shaped words.
    if any(token in normalized for token in ("不要", "别", "取消", "不用")):
        return BridgeResult(
            BridgeKind.CLARIFICATION, original_text, None, "检测到否定或取消，不发送设备请求。"
        )

    if normalized in {"开灯", "打开灯", "帮我开灯", "把灯打开"}:
        return BridgeResult(BridgeKind.AGENT_REQUEST, original_text, "开灯", "将提交开灯请求并等待授权。")
    if normalized in {"关灯", "关闭灯", "帮我关灯", "把灯关掉"}:
        return BridgeResult(BridgeKind.AGENT_REQUEST, original_text, "关灯", "将提交关灯请求并等待授权。")
    if normalized in {"切换到自动模式", "自动模式", "AUTO"}:
        return BridgeResult(
            BridgeKind.AGENT_REQUEST,
            original_text,
            "将灯光控制模式切换为 AUTO",
            "将提交模式切换请求并等待授权。",
        )
    if normalized in {"切换到远程模式", "远程模式", "REMOTE"}:
        return BridgeResult(
            BridgeKind.AGENT_REQUEST,
            original_text,
            "将灯光控制模式切换为 REMOTE",
            "将提交模式切换请求并等待授权。",
        )
    if normalized in {"灯开了吗", "灯是开着吗", "灯的状态"}:
        return BridgeResult(BridgeKind.AGENT_REQUEST, original_text, "灯开了吗", "将查询当前灯光状态。")

    return BridgeResult(
        BridgeKind.CLARIFICATION,
        original_text,
        None,
        "暂不能安全地将这句话转成设备动作，请明确说“开灯”“关灯”或控制模式。",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="classify XiaoXing natural-language input without side effects")
    parser.add_argument("text")
    result = submit_natural_language(parser.parse_args().text)
    print(json.dumps(asdict(result), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
