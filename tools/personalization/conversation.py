"""Backend-owned clarification slots; a choice is never an action grant."""
from __future__ import annotations

import re

from .dialogue import explicit_target, uncertain_state
from .domain import AppError, now
from .planner import _name_in
from .condition_scope import mentions_state


LABELS = {"ON": "开灯", "OFF": "关灯", "AUTO": "恢复自动"}
SHORT_ANSWERS = {
    "once": ("就这次", "就这一次", "只改这次", "只改这一次", "这一次", "本次", "临时的"),
    "long_term": ("以后都这样", "以后也这样", "长期的", "长期保存", "记住这个"),
    "ON": ("开灯", "开着吧", "让灯亮着"),
    "OFF": ("关灯", "关着吧", "先关着吧", "那就关着吧", "熄灯"),
    "AUTO": ("恢复自动", "切回自动", "自动吧"),
    "resting": ("有人休息", "他在睡觉", "室友在睡觉"),
    "awake": ("没人休息", "没有人在休息", "大家都醒着"),
}


def compact(text):
    return text.strip(" \n，。！？,.!?")


def ordinal(text):
    """Only a complete positional answer, never a substring in a new instruction."""
    match = re.fullmatch(r"(?:就选|选择|我选|选|用)?第([一二三四五六七八九十\d]{1,3})(?:个|项)(?:吧|就行)?", compact(text))
    if not match:
        return None
    number = match[1]
    if number.isascii() and number.isdigit():
        return int(number)
    digits = {v: i for i, v in enumerate("零一二三四五六七八九")}
    if number in digits:
        return digits[number]
    if number == "十":
        return 10
    if number.startswith("十") and number[1:] in digits:
        return 10 + digits[number[1:]]
    if number == "二十":
        return 20
    return 0


class ConversationFlow:
    def __init__(self, app):
        self.app = app

    def current_question(self, identity, task, previous):
        if not previous or not previous.get("clarification") or previous["status"] != "NEEDS_INPUT" or previous["expires_at"] <= now() or previous["device_id"] != task["device_id"]:
            return None
        record = previous.get("memory")
        try:
            if record:
                current = self.app.store.get(identity["id"], record["id"])
                if not current["enabled"] or current["version"] != previous.get("expected_version"):
                    return None
            for scene_id, version in previous.get("clarification_versions", {}).items():
                current = self.app.store.get(identity["id"], scene_id)
                if not current["enabled"] or current["version"] != version:
                    return None
        except AppError:
            return None
        return previous

    def retain_question(self, identity, task, previous):
        parent = self.current_question(identity, task, previous)
        if not parent:
            return False
        for key in ("memory", "expected_version", "clarification", "clarification_versions", "requested_goal"):
            if key in parent:
                task[key] = parent[key]
        task.update(status="NEEDS_INPUT", outcome="DialogueNeedsInput", clarified_task_id=parent["request_id"],
            expires_at=min(task["expires_at"], parent["expires_at"]),
            detail="还不能确定你选哪一种。请从当前选项中明确选择；我没有改变习惯或执行动作。")
        return True

    def select_understood(self, identity, task, previous, selection, records):
        parent = self.current_question(identity, task, previous)
        if parent and parent['clarification']['kind'] != 'scene' and (uncertain_state(selection['quote']) or mentions_state(selection['quote'])):
            raise AppError("当前状态必须经过带事实原话的核对，不能仅用选项代替。", 502, "UNGROUNDED_UNDERSTANDING")
        if parent and selection['label'] is None:
            self.retain_question(identity, task, parent)
            return
        options = (parent or {}).get("clarification", {}).get("options", [])
        matches = [o for o in options if o["label"] == selection["label"]]
        if not parent or len(matches) != 1:
            task.update(status="NEEDS_INPUT", outcome="NoClarification", detail="这个选择没有可承接的当前有效问题，请重新说明场景与目标。")
            return
        task["trace"].append({"stage": "understanding", "detail": f"将本句「{selection['quote']}」理解为当前选项「{selection['label']}」；未授予设备动作权限。"})
        self.resolve(identity, task, parent, matches[0], records)

    def explain(self, task, text, records, context, source=None):
        name = _name_in(text, records)
        record = next((r for r in records if r["spec"]["name"] == name), None) or context or (source or {}).get("memory")
        if record and not record["enabled"]:
            return
        if mentions_state(text) and record:
            self.clarify(task, "condition", record, source=source)
            if name and re.search(r"帮我(?:准备|安排)|给我准备|我要(?:阅读|看书)|准备阅读|进入阅读", text) and not re.search(r"如果|假如|要是|一旦|只要|以后|每次|的时候|休息时|睡觉时", text):
                task["requested_goal"] = {"scene_id": record["id"], "version": record["version"]}
        elif record:
            self.clarify(task, "target", record, source=source)
        elif records:
            literal = explicit_target(text)
            self.clarify(task, "scene", target=literal[0] if literal else None, records=records)

    def clarify(self, task, kind, record=None, *, target=None, source=None, records=()):
        if record:
            task.update(memory=record, expected_version=record["version"])
        options = []
        if kind == "scope":
            options = [{"id": "once", "label": "只改这一次"}, {"id": "long_term", "label": "以后也这样"}]
            detail = f"你希望「{record['spec']['name']}」{LABELS[target]}。这是只改这一次，还是更新以后的习惯？"
        elif kind == "target":
            options = [{"id": key, "label": value} for key, value in LABELS.items()]
            detail = "本次希望开灯、关灯，还是恢复自动？我还没有生成设备动作。"
        elif kind == "scene":
            options = [{"id": r["id"], "label": r["spec"]["name"]} for r in records if r["enabled"]][:20]
            task["clarification_versions"] = {r["id"]: r["version"] for r in records if any(o["id"] == r["id"] for o in options)}
            detail = "这次使用哪个已保存的场景？"
        else:
            options = [{"id": "resting", "label": "当前有人休息"}, {"id": "awake", "label": "当前没有人在休息"}]
            detail = "我还不能把假设或疑问当作事实。请核对：现在有人休息，还是没有人在休息？"
        task.update(status="NEEDS_INPUT", outcome="DialogueNeedsInput", detail=detail,
            clarification={"kind": kind, "target": target,
                "source_task_id": source["request_id"] if source else None, "options": options})

    def intercept(self, identity, body, task, records, context, source, previous):
        text = body["text"]
        value = compact(text)
        active = previous if previous and previous.get("clarification") and previous["status"] == "NEEDS_INPUT" and previous["expires_at"] > now() else None
        selection = body.get("clarification")
        selected = None
        # This boundary precedes the provider: a copied quote may be perfectly
        # grounded text while still expressing somebody else's choice.
        if 'clarification' not in body and self.current_question(identity, task, previous) and re.search(r'[“”「」『』\"‘’]', text):
            self.retain_question(identity, task, previous)
            task['detail'] = '引用的话还不能代表你的选择。请明确选当前哪一项；没有生成设备动作或修改习惯。'
            return True
        if "clarification" in body:
            if not isinstance(selection, dict) or set(selection) != {"request_id", "option_id"}:
                raise AppError("澄清选项格式无效。")
            if not active or selection["request_id"] != active["request_id"]:
                raise AppError("这条澄清已过期或被新请求替代，请重新说明需求。", 409, "STALE_CLARIFICATION")
            selected = next((o for o in active["clarification"]["options"] if o["id"] == selection["option_id"] and o["label"] == text), None)
            if selected is None:
                raise AppError("请选择原澄清中的选项。", 400, "INVALID_CLARIFICATION")
        elif active:
            matches = [o for o in active["clarification"]["options"] if value == o["label"] or value in SHORT_ANSWERS.get(o["id"], ())]
            if len(matches) == 1:
                selected = matches[0]
            position = ordinal(text)
            if selected is None and position is not None:
                if 1 <= position <= min(20, len(active["clarification"]["options"])):
                    selected = active["clarification"]["options"][position - 1]
                else:
                    self.retain_question(identity, task, active)
                    if task["status"] == "RUNNING":
                        task.update(status="NEEDS_INPUT", outcome="NoClarification", detail="这个问题已变化，请重新说明需求。")
                    return True
        if selected:
            if task["device_id"] != active["device_id"]:
                raise AppError("澄清关联的设备范围已变化，请重新说明需求。", 409, "STALE_CLARIFICATION")
            self.resolve(identity, task, active, selected, records)
            return True
        if ordinal(text) is not None:
            task.update(status="NEEDS_INPUT", outcome="NoClarification", detail="这个序号没有当前有效选项，请说明场景与目标。")
            return True
        if value in set(SHORT_ANSWERS["once"] + SHORT_ANSWERS["long_term"]):
            task.update(status="NEEDS_INPUT", outcome="NoClarification", detail="这句短答没有可承接的当前问题，请带上场景和本次目标。")
            return True
        if value in ("你好", "嗨", "在吗", "您好", "hello", "hi"):
            task.update(status="SUCCESS", outcome="ConversationReply", detail="你好，我是小星。可以告诉我想用哪个场景，也可以教我习惯、纠正安排或查看采用的依据。")
            return True
        if re.fullmatch(r"(?:你|小星)?(?:能做什么|会做什么|有什么功能|能干什么)", value):
            task.update(status="SUCCESS", outcome="ConversationReply", detail="我可以按账号记住场景、准备灯光计划、处理临时例外和经你确认的反馈。目前灯光目标支持开灯、关灯与自动控制；保存习惯和执行动作会分别确认。")
            return True
        if re.search(r"调.{0,5}(?:亮度|色温|亮一点|暗一点)|亮度|色温|太刺眼|太亮|太暗|看不清", text):
            task.update(status="NEEDS_INPUT", outcome="UnsupportedCapability", detail="当前只支持灯光开、关和自动控制，不能调亮度或色温。请说明是否要采用其中一种目标。")
            return True
        name = _name_in(text, records)
        record = next((r for r in records if r["spec"]["name"] == name), None) or context or (source or {}).get("memory")
        target = explicit_target(text)
        mentioned = [r for r in records if r["spec"]["name"] in text or any(a in text for a in r.get("aliases", []))]
        edit = re.match(r"(?:把|将)?(.+?)(?:改成|改为|换成)", compact(text))
        named_edit = bool(edit and not re.search(r"[，。；,;]|不是|理解|弄错|这次|本次", edit[1]) and edit[1] not in ("它", "这个", "刚才的", "刚才那个"))
        if target and (len(mentioned) > 1 or (not name and named_edit)):
            self.clarify(task, "scene", target=target[0], records=records)
            return True
        if record and re.search(r"开灯.*(?:还是|或者|也行|都行).*关灯|关灯.*(?:还是|或者|也行|都行).*开灯", text):
            self.clarify(task, "target", record, source=source)
            return True
        # A bare edit does not establish whether the user's habit should be changed.
        if record and target and re.search(r"改成|改为|换成", text) and not re.search(r"以后|今后|每次|长期|记住|今天|这次|本次|暂时|只改|先|不要改|不改|别改", text):
            self.clarify(task, "scope", record, target=target[0], source=source)
            return True
        if record and target and re.search(r"先关着|先开着|那就|熄灯|切回自动|让灯亮", text) and not re.search(r"记住|以后|每次|长期|如果|假如|要是|可能|也许|[“”「」\"]|睡觉|休息", text):
            self.plan(identity, task, record, target[0], False)
            return True
        return False

    def resolve(self, identity, task, parent, option, records):
        value = parent["clarification"]
        task["expires_at"] = min(task["expires_at"], parent["expires_at"])
        record = parent.get("memory")
        if record:
            current = self.app.store.get(identity["id"], record["id"])
            if not current["enabled"] or current["version"] != parent["expected_version"]:
                raise AppError("关联场景已变化，请重新说明需求。", 409, "STALE_MEMORY")
            record = current
        task["clarified_task_id"] = parent["request_id"]
        if value["kind"] == "policy":
            from .reasoning import resolve_review
            resolve_review(self.app, identity, task, parent, option)
        elif value["kind"] == "scene":
            record = next((r for r in records if r["id"] == option["id"] and r["enabled"]), None)
            if not record:
                raise AppError("这个场景已不可用。", 409, "STALE_MEMORY")
            if record["version"] != parent.get("clarification_versions", {}).get(record["id"]):
                raise AppError("这个场景已变化，请重新选择。", 409, "STALE_MEMORY")
            if value["target"]:
                self.clarify(task, "scope", record, target=value["target"])
            else:
                self.plan(identity, task, record, record["spec"]["start"], False, default=True)
        elif not record:
            raise AppError("请先明确已保存的场景。")
        elif value["kind"] == "scope":
            self.plan(identity, task, record, value["target"], option["id"] == "long_term")
        elif value["kind"] == "target":
            self.plan(identity, task, record, option["id"], False)
        else:
            # Choosing a condition remains a review proposal, never an action grant.
            from .dialogue import proposal
            fact = {"key": "other_resting", "value": option["id"] == "resting", "quote": option["label"]}
            self.app.dialogue.intercept(identity, option["label"], task, records, record, None, None,
                _understood=proposal("condition", facts=[fact], scope="once"))
            goal = parent.get("requested_goal")
            if goal:
                from .reasoning import goal_text
                task["dialogue"]["resume_text"] = goal_text(record, goal)
                task["expires_at"] = min(task["expires_at"], parent["expires_at"])

    def plan(self, identity, task, record, target, permanent, default=False):
        label = LABELS[target]
        text = f"以后{record['spec']['name']}时保持{label}。" if permanent else f"这次{record['spec']['name']}先{label}，不要改我的习惯。"
        answer = {"intent": "correct" if permanent else "apply", "scene_name": record["spec"]["name"],
            "patch": {} if default else {"start": target}, "temporary": not permanent and not default, "reply": ""}
        task["trace"].append({"stage": "understanding", "detail": "已按当前澄清与保存的场景补齐请求，未继承任何动作授权。"})
        self.app._interpret(identity["id"], text, answer, self.app.store.list(identity["id"]), record, task)
