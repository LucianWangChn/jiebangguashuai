"""Grounded dialogue proposals. Parsing never grants authority or writes confirmed facts."""
from __future__ import annotations

import os
import re

from .domain import AppError, decision
from .planner import AgentArtsPlanner
from .condition_scope import mentions_state, local_facts


def proposal(operation="pass", *, facts=None, target=None, target_quote=None, scope="unknown", verdict=None, reason=None):
    return {"operation": operation, "facts": facts or [], "target": target, "target_quote": target_quote,
            "scope": scope, "verdict": verdict, "reason": reason, "scene_decision": None}


def explicit_target(text: str):
    # Negated targets are not their opposite. Conflicting targets remain unknown.
    hits = [(value, match.group()) for value, pattern in (
        ("ON", r"开灯|把灯打开|灯打开|保持亮着|先开着|让灯亮(?:着|起来)"),
        ("OFF", r"关灯|把灯关掉|灯关掉|把灯熄灭|熄灯|先关着|保持关着"),
        ("AUTO", r"恢复自动|切回自动|自动控制|AUTO"),
    ) for match in re.finditer(pattern, text, re.I)
        if not re.search(r"(?:不要|别|不想|不用|不是|不再|不许|没说|没有说)[^，。；,;]{0,6}$", text[:match.start()])]
    return hits[0] if len({h[0] for h in hits}) == 1 else None


def uncertain_state(text: str) -> bool:
    """An action question does not turn a separate state assertion into a question."""
    for clause in re.split(r"[，。；,;\n]", text):
        if mentions_state(clause) and re.search(r"如果|假如|要是|一旦|只要|可能|也许|大概|是不是|是否|会不会|吗|？|\?|说[过了]?|[“”「」\"]", clause):
            return True
    return False


def validate_proposal(value, text: str) -> dict:
    keys = {"operation", "facts", "target", "target_quote", "scope", "verdict", "reason", "scene_decision"}
    if not isinstance(value, dict) or set(value) not in (keys, keys | {"selection"}):
        raise AppError("对话理解返回了不支持的字段。", 502, "INVALID_UNDERSTANDING")
    if value["operation"] not in ("pass", "condition", "feedback", "correction", "rule", "clarify", "pause", "resume", "cancel", "question", "select") or value["scope"] not in ("once", "long_term", "unknown"):
        raise AppError("对话理解的操作或范围无效。", 502, "INVALID_UNDERSTANDING")
    if value["verdict"] not in (None, "accept", "reject", "correct") or value["target"] not in (None, "ON", "OFF", "AUTO"):
        raise AppError("对话理解的目标或反馈无效。", 502, "INVALID_UNDERSTANDING")
    selection = value.get("selection")
    if value["operation"] == "select":
        if not isinstance(selection, dict) or set(selection) != {"label", "quote"}:
            raise AppError("选项理解缺少当前标签或原话。", 502, "INVALID_UNDERSTANDING")
        if (selection['label'] is not None and (not isinstance(selection['label'], str) or not 1 <= len(selection['label']) <= 100)) or not isinstance(selection['quote'], str) or not 1 <= len(selection['quote']) <= 200:
            raise AppError("选项理解字段无效。", 502, "INVALID_UNDERSTANDING")
        if selection["quote"] not in text:
            raise AppError("选项理解缺少本句原话依据。", 502, "UNGROUNDED_UNDERSTANDING")
        if value["facts"] != [] or any(value[k] is not None for k in ("target", "target_quote", "verdict", "reason", "scene_decision")) or value["scope"] != "unknown":
            raise AppError("选项理解不能夹带新事实、目标或授权。", 502, "INVALID_UNDERSTANDING")
        if re.search(r'[“”「」『』\"‘’]', text):
            raise AppError("引用的话不能直接当作你选择当前选项。", 502, "UNGROUNDED_UNDERSTANDING")
        if selection['label'] is not None and re.search(r"(?:不要|别|不选|不想选).{0,3}(?:第[一二三四五六七八九十\d]+(?:个|项)|" + re.escape(selection["label"]) + r")", text):
            raise AppError("否定选项不能反推选择，请明确当前选项。", 502, "UNGROUNDED_UNDERSTANDING")
        # A selected scene is a noun reference, not a rest-state assertion. The
        # live backend question decides whether state evidence is required.
        return value
    elif selection is not None:
        raise AppError("只有选项操作可以返回选项。", 502, "INVALID_UNDERSTANDING")
    if value["operation"] in ("pause", "resume", "cancel", "question"):
        if value["facts"] != [] or any(value[key] is not None for key in ("target", "target_quote", "verdict", "reason", "scene_decision")) or value["scope"] != "unknown":
            raise AppError("对话承接提案不能夹带事实、目标或决定。", 502, "INVALID_UNDERSTANDING")
        if value["operation"] == "resume" and re.search(r"(?:不要|别|不用|不许).{0,4}(?:继续|恢复|接着)", text):
            raise AppError("否定继续不能被解释成恢复。", 502, "UNGROUNDED_UNDERSTANDING")
        if value["operation"] == "resume" and mentions_state(text):
            raise AppError("本句重新提到状态，请先核对当前条件，再继续原安排。", 502, "UNGROUNDED_UNDERSTANDING")
    if not isinstance(value["facts"], list) or len(value["facts"]) > 1:
        raise AppError("对话条件超出支持范围。", 502, "INVALID_UNDERSTANDING")
    for fact in value["facts"]:
        if not isinstance(fact, dict) or set(fact) != {"key", "value", "quote"} or fact["key"] != "other_resting":
            raise AppError("对话条件字段无效。", 502, "INVALID_UNDERSTANDING")
        if fact["value"] is not None and type(fact["value"]) is not bool:
            raise AppError("对话条件值无效。", 502, "INVALID_UNDERSTANDING")
        if not isinstance(fact["quote"], str) or not 1 <= len(fact["quote"]) <= 200 or fact["quote"] not in text:
            raise AppError("对话条件缺少原话依据。", 502, "UNGROUNDED_UNDERSTANDING")
        if not mentions_state(fact["quote"]):
            raise AppError("这段原话不能作为休息条件的依据。", 502, "UNGROUNDED_UNDERSTANDING")
    target_quote, reason = value["target_quote"], value["reason"]
    if value["operation"] != "correction" and (value["target"] is not None or target_quote is not None):
        raise AppError("当前对话操作不能夹带动作目标。", 502, "INVALID_UNDERSTANDING")
    if target_quote is not None and (not isinstance(target_quote, str) or not target_quote or len(target_quote) > 80 or target_quote not in text):
        raise AppError("目标缺少原话依据。", 502, "UNGROUNDED_UNDERSTANDING")
    if value["target"] is not None and (not target_quote or explicit_target(target_quote) is None or explicit_target(target_quote)[0] != value["target"]):
        raise AppError("目标不能由否定或推测补出。", 502, "UNGROUNDED_UNDERSTANDING")
    if value["target"] is not None and (explicit_target(text) is None or explicit_target(text)[0] != value["target"]):
        raise AppError("本句目标不明确或包含否定，需重新说明。", 502, "UNGROUNDED_UNDERSTANDING")
    if reason is not None and (not isinstance(reason, str) or not 1 <= len(reason) <= 400 or reason not in text or not re.search(r"因为|原因是|是由于", text)):
        raise AppError("没有明确说明的原因保持未知。", 502, "UNGROUNDED_UNDERSTANDING")
    if value["scope"] == "long_term" and (not re.search(r"以后|今后|每次|长期|记住", text) or re.search(r"不要记住|别记住|不要保存|不保存|不要改.*习惯|不改.*习惯", text)):
        raise AppError("没有明确的长期保存意图。", 502, "UNGROUNDED_UNDERSTANDING")
    if value["operation"] == "correction" and not re.search(r"不是这个意思|理解错|弄错|说错|改为|改成|只改这一次|这次.*(?:关灯|开灯|自动)|不是(?:开灯|关灯|恢复自动).*(?:而是|是|我是说)", text):
        raise AppError("没有明确修正意图。", 502, "UNGROUNDED_UNDERSTANDING")
    if value["operation"] == "feedback" and not re.search(r"不要|别|取消|拒绝|不行|不对|不合适|不错|合适|满意|很好|理解错|弄错", text):
        raise AppError("没有明确反馈意图。", 502, "UNGROUNDED_UNDERSTANDING")
    if value["operation"] == "feedback" and value["verdict"] not in ("accept", "reject", "correct"):
        raise AppError("反馈决定尚不明确。", 502, "INVALID_UNDERSTANDING")
    if value["verdict"] == "accept" and re.search(r"不满意|不合适|不行|拒绝|不要|取消", text):
        raise AppError("拒绝不能被解释成认可。", 502, "UNGROUNDED_UNDERSTANDING")
    if uncertain_state(text) and value["operation"] not in ("clarify", "rule", "question", "pause", "cancel"):
        raise AppError("假设或疑问不能成为本次事实或动作。", 502, "STATE_REVIEW_REQUIRED")
    if value["operation"] == "pass" and mentions_state(text) and not re.search(r"记住|以后|每次", text):
        raise AppError("当前状态需要核对，不能跳过条件直接生成动作。", 502, "STATE_REVIEW_REQUIRED")
    if value["scene_decision"] is not None:
        if value["operation"] != "pass":
            raise AppError("场景决策与对话操作冲突。", 502, "INVALID_UNDERSTANDING")
        decision(value["scene_decision"])
    return value


class LocalUnderstanding:
    name = "local_rules"

    def analyze(self, text: str, context: dict, session: str) -> dict:
        facts = local_facts(text)
        reason_match = re.search(r"(?:因为|原因是|是由于)([^。；;\n]+)", text)
        reason = reason_match.group(1).split("，以后")[0].strip(" ，,")[:400] if reason_match else None
        scope = "long_term" if re.search(r"以后|今后|每次|长期|记住", text) and not re.search(r"不要记住|别记住|不保存|不要保存|不改.*习惯|不要改.*习惯", text) else "once"
        target = explicit_target(re.split(r"(?:不要改|不改|别改).*(?:习惯|偏好)", text)[0])
        if scope == "long_term" and re.search(r"这种情况|有人.*休息|休息时", text) and re.search(r"先问|先询问|先确认", text):
            # Conditions in a future rule are not current-world assertions.
            return proposal("rule", facts=facts, scope=scope)
        if context.get("source_task") and re.search(r"不是这个意思|理解错|弄错|只改这一次|改为|改成", text):
            if target:
                return proposal("correction", facts=facts, target=target[0], target_quote=target[1], scope=scope)
            if not facts:
                return proposal("clarify")
        if context.get("source_task") and re.search(r"不要开灯|别开灯|不要关灯|别关灯|取消|拒绝|不行|不合适|不错|很满意|安排很好", text):
            verdict = "accept" if re.search(r"不错|很满意|安排很好", text) else "reject"
            return proposal("feedback", facts=facts, scope=scope, verdict=verdict, reason=reason)
        if facts:
            return proposal("condition", facts=facts, scope="once")
        if mentions_state(text) and not re.search(r"记住|以后|每次", text):
            return proposal("clarify")
        return proposal()


class AgentArtsUnderstanding:
    """Same documented InvokeRuntime transport; separate workflow and bounded output contract."""
    name = "agentarts"

    def __init__(self, runtime: AgentArtsPlanner):
        self.runtime = runtime

    @classmethod
    def from_environment(cls):
        return cls(AgentArtsPlanner(os.getenv("JBG_DIALOGUE_AGENTARTS_INVOKE_URL", ""),
            os.getenv("JBG_DIALOGUE_AGENTARTS_AUTHORIZATION", ""), os.getenv("JBG_DIALOGUE_AGENTARTS_OUTPUT_NODE", "node_end")))

    def analyze(self, text: str, context: dict, session: str) -> dict:
        return self.runtime.invoke({"query": text, "dialogue_context": context}, session,
                                   lambda value: validate_proposal(value, text))
