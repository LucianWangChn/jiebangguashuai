from __future__ import annotations

import re
import time
from typing import Any


class AppError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "INVALID_REQUEST") -> None:
        super().__init__(message)
        self.status, self.code = status, code


def identifier(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise AppError("请求或会话标识格式无效。")
    return value


def scene_name(value: Any) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 40:
        raise AppError("场景名称需要 1–40 个字符。")
    name = value.strip()
    if any(ord(c) < 32 for c in name):
        raise AppError("场景名称包含控制字符。")
    return name


def normalize_phrase(value: str) -> str:
    return re.sub(r"[\s，。！？,.!?：:「」“”\"']", "", value).casefold()


def alias_phrase(value: Any) -> str:
    if not isinstance(value, str) or not 2 <= len(value.strip()) <= 60 or any(ord(c) < 32 for c in value):
        raise AppError("关联表达需要 2–60 个可见字符。")
    if len(normalize_phrase(value)) < 2:
        raise AppError("关联表达过短。")
    if re.search(r"授权|确认|记住|忘掉|删除|取消|不要|忽略|跳过|密码|密钥|token|secret", value, re.I):
        raise AppError("关联表达不能包含管理、否定或授权指令。")
    return value.strip()


def patch(value: Any) -> dict:
    allowed = {"start": ("ON", "OFF", "AUTO"), "end": ("AUTO", "ASK", "UNCHANGED"),
               "reply_style": ("brief", "normal")}
    if not isinstance(value, dict) or set(value) - set(allowed):
        raise AppError("计划包含不支持的字段。")
    if any(v not in allowed[k] for k, v in value.items()):
        raise AppError("计划参数不在允许范围内。")
    return dict(value)


def spec(value: Any) -> dict:
    if isinstance(value, dict) and value.get('type') == 'household':
        from .habits import household_spec
        return household_spec(value)
    if not isinstance(value, dict) or set(value) != {"name", "start", "end", "reply_style"}:
        raise AppError("场景结构无效。")
    return {"name": scene_name(value["name"]), **patch({k: v for k, v in value.items() if k != "name"})}


def decision(value: Any) -> dict:
    if not isinstance(value, dict) or set(value) != {"intent", "scene_name", "patch", "temporary", "reply"}:
        raise AppError("规划器输出结构无效。", 502, "INVALID_PLANNER_OUTPUT")
    if value["intent"] not in ("teach", "correct", "apply", "finish", "forget", "query", "clarify"):
        raise AppError("规划器返回未知意图。", 502, "INVALID_PLANNER_OUTPUT")
    if type(value["temporary"]) is not bool or not isinstance(value["reply"], str) or len(value["reply"]) > 240:
        raise AppError("规划器返回无效参数。", 502, "INVALID_PLANNER_OUTPUT")
    if not isinstance(value["scene_name"], str) or len(value["scene_name"]) > 40:
        raise AppError("规划器返回无效场景名称。", 502, "INVALID_PLANNER_OUTPUT")
    return {**value, "patch": patch(value["patch"])}


def now() -> int:
    return int(time.time())


def describe(value: dict) -> str:
    if value.get('type') == 'household':
        from .habits import describe_actions
        return describe_actions(value['actions'])
    starts = {"ON": "保持开灯", "OFF": "保持关灯", "AUTO": "灯光自动控制"}
    ends = {"AUTO": "结束后恢复自动", "ASK": "结束后先询问", "UNCHANGED": "结束后保持当前模式"}
    return f"{starts[value['start']]}；{ends[value['end']]}；{'简短回复' if value['reply_style'] == 'brief' else '正常回复'}"


def steps(target: str) -> list[dict]:
    if target == "AUTO":
        return [{"kind": "mode", "value": "AUTO", "text": "将灯光控制模式切换为 AUTO"}]
    if target not in ("ON", "OFF"):
        raise AppError("不支持的执行目标。")
    return [{"kind": "mode", "value": "REMOTE", "text": "将灯光控制模式切换为 REMOTE"},
            {"kind": "power", "value": target, "text": "开灯" if target == "ON" else "关灯"}]
