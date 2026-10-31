from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from .domain import AppError, decision, normalize_phrase


def _result(intent: str, name: str = "", values: dict | None = None, temporary: bool = False, reply: str = "") -> dict:
    return decision({"intent": intent, "scene_name": name, "patch": values or {}, "temporary": temporary, "reply": reply})


def _name_in(text: str, scenes: list[dict]) -> str:
    normalized = normalize_phrase(text)
    matches = [r["spec"]["name"] for r in scenes if normalize_phrase(r["spec"]["name"]) in normalized
               or any(normalize_phrase(a) in normalized for a in r.get("aliases", []))]
    if len(matches) == 1:
        return matches[0]
    # Explicitly bounded offline aliases, not a claim of general model understanding.
    for aliases, label in [(("看书", "看会儿书", "读书"), "阅读"), (("学习", "工作"), "专注"), (("回家",), "回家")]:
        if any(a in text for a in aliases):
            found = [r["spec"]["name"] for r in scenes if label in r["spec"]["name"]]
            if len(found) == 1:
                return found[0]
    return ""


def _targets(text: str) -> dict:
    values: dict = {}
    # Split start from ending clauses so ending AUTO cannot overwrite starting ON.
    start = re.split(r"结束(?:后|时)?|完成(?:后|时)?", text, maxsplit=1)[0]
    if re.search(r"(?:保持|一直|常亮|就|需要|希望|把灯|让灯|灯光)?(?:开启|开灯|打开|开着|亮着|常亮)", start):
        values["start"] = "ON"
    if re.search(r"关灯|关闭|关着|熄灭", start):
        values["start"] = "OFF"
    if re.search(r"自动|AUTO", start, re.I):
        values["start"] = "AUTO"
    if re.search(r"结束|完成", text):
        ending = re.split(r"结束(?:后|时)?|完成(?:后|时)?", text, maxsplit=1)[1]
        if re.search(r"(?:不要|别|不再).{0,8}(?:恢复|自动)|先问|先询问|先确认", ending):
            values["end"] = "ASK"
        elif re.search(r"恢复自动|AUTO", ending, re.I):
            values["end"] = "AUTO"
        elif re.search(r"保持|不改变|不修改", ending):
            values["end"] = "UNCHANGED"
    if re.search(r"简短|简洁|少说|短一点", text):
        values["reply_style"] = "brief"
    elif re.search(r"正常回复|回答正常|详细一点", text):
        values["reply_style"] = "normal"
    return values


def explicit_scene_request(text, records):
    """A known scene named in a whole request is not a claim about another resident."""
    value = re.sub(r'[\s，。！!,]', '', text)
    for record in records:
        if not record['enabled']:
            continue
        names = '|'.join(re.escape(n) for n in [record['spec']['name'], *record.get('aliases', [])])
        if re.fullmatch(rf'(?:请|帮我)?(?:进入|开始|开启)(?:{names})(?:状态|场景|模式)?|按(?:{names})习惯准备|我要(?:{names})(?:帮我准备一下|帮我安排一下)?|(?:今天|这次|本次)(?:{names})先(?:开灯|关灯|恢复自动)(?:别改我的习惯|不要改我的习惯)?', value):
            return True
    return False


class LocalPlanner:
    name = "local_rules"

    def plan(self, text: str, scenes: list[dict], context: dict | None, session: str) -> dict:
        normalized = re.sub(r"[\s，。！？,.!?：:]", "", text)
        if len([r for r in scenes if normalize_phrase(r["spec"]["name"]) in normalize_phrase(normalized)
                or any(normalize_phrase(a) in normalize_phrase(normalized) for a in r.get("aliases", []))]) > 1:
            return _result("clarify", reply="本地模式一次处理一个场景，请明确本次使用哪一个。")
        name = _name_in(normalized, scenes)
        temporary = bool(re.search(r"今天|这次|本次|暂时|先别|不要改|别改|只想", normalized))
        previous = context["spec"]["name"] if context else ""
        if any(w in normalized for w in ("忘掉", "忘记", "删除", "清除")):
            return _result("forget", name or (previous if re.search(r"这个|这条|刚才|当前|它", normalized) else ""))
        if temporary:
            if not name and not _targets(normalized) and not re.search(r'帮我准备|帮我安排|按我的习惯|照我的习惯', normalized):
                return _result('clarify', reply='我还没听到具体的控制需求。这句话没有保存成习惯，也没有生成设备动作。')
            name = name or previous
            # Negated action is a no-action exception, not the opposite command.
            if re.search(r"别开灯|不要开灯|不控制|只想听|只是拿|马上就走", normalized):
                return _result("clarify", name, temporary=True, reply="本次不控制设备，长期场景保持不变。")
            return _result("apply", name, _targets(normalized), True)
        if normalized in ("我的记忆", "我的习惯", "我的偏好") or any(w in normalized for w in ("我的习惯是什么", "我的偏好是什么", "记住了什么", "有哪些场景", "记得什么", "为什么")):
            return _result("query", name or (previous if "为什么" in normalized else ""))
        teaching = bool(re.search(r"记住|以后|今后|每次|长期", normalized))
        if teaching:
            if re.search(r"不要记住|别记住|不用记|不要保存|不保存", normalized):
                return _result("clarify", reply="没有保存长期记忆。请明确本次需要执行的目标。")
            explicit = re.search(r"(?:以后)?(?:当)?我说[「“\"']?(.+?)[」”\"']?(?:的时候|时(?=就)|就|，|,)", text)
            if explicit:
                name = explicit.group(1).strip(" ，,「」“”\"'")
            else:
                match = re.search(r"(?:记住[，,：:]?|以后[，,：:]?)(?:我)?(.{1,20}?)(?:的时候|时|状态|模式)", normalized)
                if match:
                    name = match.group(1)
                elif not name and re.search(r"改成|改为|说错|以后", normalized):
                    name = previous
            values = _targets(normalized)
            if not values:
                return _result('clarify', reply='这句话没有给出需要长期保存的目标，所以没有创建习惯。若要控制设备，请告诉我本次目标。')
            if re.search(r"不要开灯|别开灯", re.split(r"结束|完成", normalized)[0]):
                return _result("clarify", name, reply="请把长期目标明确为保持开灯、保持关灯或自动控制。")
            existing = next((r for r in scenes if r["spec"]["name"] == name), None)
            return _result("correct" if existing else "teach", name, values)
        if re.search(r"结束|完成|看完|读完", normalized) and (name or previous):
            return _result("finish", name or previous)
        if re.search(r"不要|不许|别开|别关|取消|先等等|等一下", normalized):
            return _result("clarify", name, reply="已停止尚未执行的计划。本次不发送设备动作。")
        if not name and normalized in ("按我的习惯来", "按我的偏好来", "帮我准备一下", "照我的习惯来", "照我的偏好来"):
            name = previous
        alias_hit = any(normalize_phrase(a) in normalize_phrase(normalized) for r in scenes if r["spec"]["name"] == name for a in r.get("aliases", []))
        if name and (name in normalized or alias_hit or re.search(r"准备|习惯|开始|进入|看书|看会儿书|读书|学习|工作", normalized)):
            return _result("apply", name)
        return _result("clarify", reply="我还没确定你想控制哪台设备、使用哪个场景，还是只想聊聊。可以补充设备和目标；这句话不会自动变成新习惯。")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class AgentArtsPlanner:
    """Published InvokeRuntime transport. Live service remains a separate evidence gate."""

    name = "agentarts"

    def __init__(self, url: str, authorization: str, output_node: str = "node_end", opener=None) -> None:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise AppError("AgentArts 需要无凭据、无查询参数的精确 HTTPS 调用地址。")
        if not re.fullmatch(r"/runtimes/[A-Za-z0-9_-]{1,64}/invocations", parsed.path):
            raise AppError("AgentArts 调用地址格式无效。")
        if not authorization.strip() or "\r" in authorization or "\n" in authorization:
            raise AppError("AgentArts 鉴权配置缺失或无效。")
        self.url, self.authorization, self.output_node = url, authorization, output_node
        self.opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    @classmethod
    def from_environment(cls):
        return cls(os.getenv("JBG_AGENTARTS_INVOKE_URL", ""), os.getenv("JBG_AGENTARTS_AUTHORIZATION", ""),
                   os.getenv("JBG_AGENTARTS_OUTPUT_NODE", "node_end"))

    def plan(self, text: str, scenes: list[dict], context: dict | None, session: str) -> dict:
        # Only this authenticated user's records leave the process, without source transcripts.
        inputs = {"query": text, "scenes": [{"spec": s["spec"], "enabled": s["enabled"], "aliases": s.get("aliases", [])} for s in scenes],
                  "current_scene": context["spec"]["name"] if context else ""}
        return self.invoke(inputs, session)

    def invoke(self, inputs: dict, session: str, validator=decision) -> dict:
        headers = {"Authorization": self.authorization, "Content-Type": "application/json", "Accept": "text/event-stream, application/json",
                   "X-Invoke-Mode": "published", "x-hw-agentarts-session-id": hashlib.sha256(session.encode()).hexdigest()}
        request = urllib.request.Request(self.url, data=json.dumps({"inputs": inputs}, ensure_ascii=False).encode(), headers=headers, method="POST")
        try:
            with self.opener.open(request, timeout=25) as response:
                raw = response.read(262145)
            if len(raw) > 262144:
                raise ValueError("response limit")
            return self.decode(raw.decode("utf-8"), validator)
        except Exception as exc:
            # Never return vendor response text, URLs, headers or credentials to the UI.
            raise AppError("AgentArts 暂时不可用或返回了不受支持的计划；没有执行动作。", 502, "PLANNER_UNAVAILABLE") from None

    def decode(self, raw: str, validator=decision) -> dict:
        try:
            events = [json.loads(raw)]
        except json.JSONDecodeError:
            events = []
            for block in re.split(r"\r?\n\r?\n", raw):
                data = "\n".join(line[5:].lstrip() for line in block.splitlines() if line.startswith("data:"))
                if data and data != "[DONE]":
                    events.append(json.loads(data))
        chunks = []
        for event in events:
            if not isinstance(event, dict) or event.get("event") in ("error", "failed"):
                raise ValueError("runtime error")
            data = event.get("data", {})
            if isinstance(data, dict) and data.get("node_id") == self.output_node and isinstance(data.get("text"), str):
                chunks.append(data["text"])
        # Only the configured output node is trusted; debug/tool/reasoning text is ignored.
        value = json.loads("".join(chunks))
        return validator(value)
