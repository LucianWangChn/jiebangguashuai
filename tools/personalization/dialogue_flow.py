"""Review and commit grounded proposals, keeping fact confirmation and action grants separate."""
from __future__ import annotations

import hashlib
import re

from .dialogue import LocalUnderstanding, validate_proposal, explicit_target, proposal
from .domain import AppError, now
from .planner import _name_in
from .reasoning import goal_from_task, goal_text
from .condition_scope import mentions_state, scope_problem


def acknowledgement(text: str):
    value = text.strip(" \n，。！？,.!?")
    if value in ("确认", "是的", "没错", "确认理解", "确认保存", "对，就是这样"):
        return True
    if value in ("不对", "不是", "取消", "不要保存", "不是这个意思"):
        return False
    return None


class DialogueFlow:
    def __init__(self, app, understanding=None):
        self.app = app
        self.understanding = understanding or LocalUnderstanding()

    def intercept(self, identity, text, task, records, context, source, pending, *, _understood=None) -> bool:
        store, owner, session = self.app.store, identity["id"], task["session_id"]
        ack = acknowledgement(text)
        if ack is not None:
            if pending:
                result = self.app.authorize(identity, {"request_id": pending["request_id"], "approved": ack})
                task.update(status=result["status"], detail=result["detail"], outcome="DialogueAcknowledged",
                            next_task_id=result.get("next_task_id"), acknowledged_task_id=pending["request_id"])
            else:
                task.update(status="NEEDS_INPUT", detail="当前没有待核对的对话理解。设备动作请使用对应计划的独立授权按钮。", outcome="NoPendingDialogue")
            return True
        if mentions_state(text) and not re.search(r"记住|以后|每次|今后|长期", text):
            # Even an unavailable or invalid provider cannot leave an older assertion active.
            store.clear_conditions(owner, session)
        source_fb = store.feedback_for(owner, source["request_id"]) if source else None
        public_context = {"current_scene": context["spec"]["name"] if context else "", "source_task": None}
        public_context["scenes"] = [{"spec": r["spec"], "enabled": r["enabled"], "aliases": r.get("aliases", [])} for r in records]
        public_context["recent_turns"] = store.recent_turns(owner, session, exclude=task["request_id"])
        previous = store.latest_turn(owner, session, exclude=task["request_id"])
        try:
            focus = self.app.turns.focus(identity, task, previous)
        except AppError:
            focus = None
        if focus:
            public_context["continuation"] = {"state": "PAUSED" if (previous.get("continuation") or {}).get("state") == "PAUSED" else "ACTIVE",
                "scene_name": focus.get("memory", {}).get("spec", {}).get("name", ""),
                "target": focus["plan"][-1]["value"] if focus.get("plan") else (focus.get("clarification") or {}).get("target"),
                "kind": "clarification" if focus.get("clarification") else "action", "expires_in_seconds": max(0, focus["expires_at"] - now())}
        question = self.app.conversation.current_question(identity, task, previous)
        if question:
            public_context["clarification"] = {"kind": question["clarification"]["kind"], "options": [o["label"] for o in question["clarification"]["options"]]}
        if source:
            public_context["source_task"] = {"scene_name": source["memory"]["spec"]["name"], "target": source["plan"][-1]["value"],
                "status": source["status"], "feedback_conditions": source_fb["conditions"] if source_fb else {}}
            public_context["policy_review"] = [{"source_type": r["source_type"], "condition_state": r["condition_state"],
                "reason_code": r.get("reason_code"), "use": r["use"]} for r in source.get("retrieval", [])][:12]
        provider_session = hashlib.sha256(f"{owner}:{session}:{task['request_id']}:dialogue".encode()).hexdigest()
        try:
            understood = validate_proposal(_understood if _understood is not None else self.understanding.analyze(text, public_context, provider_session), text)
        except AppError as exc:
            if exc.code != 'STATE_REVIEW_REQUIRED':
                raise
            # No local interpretation replaces the model. A rejected bypass
            # produces the existing unknown-condition question, never a plan.
            understood = proposal('clarify')
            task['trace'].append({'stage': 'conditions', 'detail': '理解器未提供可用状态核对，后端要求明确当前条件；没有自动生成事实或动作。'})
        operation = understood["operation"]
        if operation == "select":
            self.app.conversation.select_understood(identity, task, previous, understood["selection"], records)
            return True
        if operation in ("pause", "resume", "cancel", "question"):
            return self.app.turns.apply_proposal(identity, text, operation, task, records, context, source, previous)
        if operation == "pass":
            if understood["scene_decision"] is not None:
                selected = understood["scene_decision"]
                if selected["intent"] == "teach" and selected["scene_name"] not in text:
                    raise AppError("新场景名称缺少你的原话依据，请明确名称。", 502, "UNGROUNDED_UNDERSTANDING")
                if selected["intent"] == "clarify":
                    selected = {**selected, "reply": "请明确场景与目标；没有执行动作。"}
                task["trace"].append({"stage": "planning", "detail": "已检查模型提出的受限场景决策；仍需核对记忆版本、约束与授权。"})
                self.app._interpret(owner, text, selected, records, context, task)
                return True
            return False
        task["trace"].append({"stage": "understanding", "detail": "已生成带原话依据的对话理解；未据此直接执行或保存长期记忆。"})
        if operation == "clarify":
            if mentions_state(text):
                store.clear_conditions(owner, session)
            task.update(status="NEEDS_INPUT", detail="这句话的条件、对象或目标还不明确。请说明当前是否有人休息，以及本次希望怎样安排；没有执行动作。", outcome="DialogueNeedsInput")
            self.app.conversation.explain(task, text, records, context, source)
            return True
        name = _name_in(text, records)
        record = next((r for r in records if r["spec"]["name"] == name), None) or (source or {}).get("memory") or context
        if not record or not record["enabled"]:
            raise AppError("请先确认一个场景，再说明本次情况或要纠正的安排。")
        problem = scope_problem(understood['facts'], text) if understood['facts'] and operation in ('condition', 'feedback', 'correction') else None
        if problem:
            store.clear_conditions(owner, session)
            self.app.conversation.explain(task, text, records, context, source)
            task.update(status='NEEDS_INPUT', outcome='ConditionScopeNeedsInput', detail=problem + '请核对当前是否有其他人在休息；没有执行动作或保存事实。')
            task['trace'].append({'stage': 'conditions', 'detail': '原话的个人/整体范围或当前时态不足，保留UNKNOWN并重新核对。'})
            return True
        facts = {f["key"]: f["value"] for f in understood["facts"]}
        if operation in ("feedback", "correction", "rule") and not source:
            raise AppError("当前会话没有可引用的场景任务，请先产生一个计划。")
        if source and operation in ("feedback", "correction", "rule"):
            record = source["memory"]
        if operation == "correction" and understood["scope"] == "long_term":
            self.app._interpret(owner, text, {"intent": "correct", "scene_name": record["spec"]["name"],
                "patch": {"start": understood["target"]}, "temporary": False, "reply": ""}, records, context, task)
            return True
        if operation == "rule":
            if not source_fb or source_fb["input"]["verdict"] == "accept" or not source_fb["conditions"] or any(v is None for v in source_fb["conditions"].values()):
                raise AppError("这次经历还没有明确的拒绝/纠正条件，请先说明反馈及当时情况，不能猜测「这种情况」。")
            facts = source_fb["conditions"]
        if operation == "condition" and (not facts or any(v is None for v in facts.values())):
            store.clear_conditions(owner, session)
            raise AppError("当前状态仍不明确，请说明现在是否有人休息。")
        if understood["facts"]:
            # A new unconfirmed assertion cannot leave an older confirmed state active.
            store.clear_conditions(owner, session)
        remaining = text
        for fact in understood["facts"]:
            remaining = remaining.replace(fact["quote"], "")
        remaining = remaining.strip(" ，。；,;\n")
        resume_text = remaining if operation == "condition" and re.search(r"准备|进入|开始|看书|看会儿书|读书|开灯|关灯", remaining) else None
        if operation == "condition" and re.search(r"(?:帮我|请|给我).{0,10}(?:准备|安排)|进入|开始|我要.{0,10}(?:看书|阅读)|准备阅读", text):
            # A model may quote the entire sentence. Preserve the original requested action,
            # rather than accidentally removing it with the supporting fact quote.
            resume_text = remaining or text
            literal = explicit_target(text)
            if literal and not re.search(r"不要(?:开|关|控制)|别(?:开|关|控制)|取消|不改变设备", text):
                label = {"ON": "开灯", "OFF": "关灯", "AUTO": "恢复自动"}[literal[0]]
                resume_text = f"今天{record['spec']['name']}先{label}，不要改我的习惯。"
        if operation == "condition" and not resume_text and previous and previous["expires_at"] > now():
            goal = None
            if previous.get("requested_goal") and (previous.get("clarification") or {}).get("kind") == "condition":
                goal = previous["requested_goal"]
            elif source and previous["request_id"] == source["request_id"] and (previous.get("clarification") or {}).get("kind") == "policy":
                goal = goal_from_task(source)
            if goal:
                resume_text = goal_text(record, goal)
                task["expires_at"] = min(task["expires_at"], previous["expires_at"])
        labels = {True: "当前有人休息", False: "当前没有其他人在休息", None: "当前是否有人休息尚不明确"}
        summary = labels[facts["other_resting"]] if "other_resting" in facts else "当时条件未明确"
        if operation == "condition":
            detail = f"我暂时理解为：{summary}。只用于当前会话的「{record['spec']['name']}」，核对后最多有效 5 分钟。请确认这是否准确。"
            if any(re.search(r"出门|不在家", f["quote"]) for f in understood["facts"]):
                detail = f"出门不一定表示所有人都未休息。请确认：本次是否按「当前没有其他人在休息」安排？只用于「{record['spec']['name']}」，最多有效 5 分钟。"
        elif operation == "feedback":
            detail = f"准备记录你对上次「{record['spec']['name']}」的{'认可' if understood['verdict'] == 'accept' else '拒绝或纠正'}；{summary}；原因：{understood['reason'] or '未知（未明确说明）'}。请核对保存；不会自动成为永久规则。"
        elif operation == "rule":
            detail = f"根据上次反馈，准备长期采用：{summary}且目标相同时先询问。仅适用于「{record['spec']['name']}」。请确认保存。"
        else:
            if understood["target"] is None:
                raise AppError("请明确本次修正为开灯、关灯还是恢复自动。")
            target_label = {"ON": "开灯", "OFF": "关灯", "AUTO": "恢复自动"}[understood["target"]]
            detail = f"准备将本次「{record['spec']['name']}」修正为{target_label}，长期习惯不变。确认理解后将生成新计划，再独立授权。"
        task.update(kind="dialogue", status="PENDING_CONFIRMATION", outcome="PendingDialogueConfirmation", detail=detail,
            memory=record, expected_version=record["version"], dialogue={"analysis": understood, "facts": facts,
                "source_task_id": source["request_id"] if source else None, "resume_text": resume_text,
                "quotes": [f["quote"] for f in understood["facts"]] + ([understood["target_quote"]] if understood["target_quote"] else [])})
        return True

    def confirm(self, identity: dict, task: dict):
        app, owner = self.app, identity["id"]
        value = task["dialogue"]
        analysis, facts, record = value["analysis"], value["facts"], task["memory"]
        operation = analysis["operation"]
        if not app.store.get(owner, record["id"])["enabled"]:
            raise AppError("关联场景已停用。", 409, "STALE_MEMORY")
        child_id = "dialogue_" + hashlib.sha256(f"{owner}:{task['request_id']}:next".encode()).hexdigest()[:40]
        if operation == "condition":
            app.store.remember_conditions(owner, task["session_id"], record["id"], task["request_id"], facts)
            app.store.remember_context(owner, task["session_id"], record["id"])
            if value["resume_text"]:
                app.submit(identity, {"request_id": child_id, "session_id": task["session_id"], "text": value["resume_text"],
                                     "device_id": task["device_id"], "conditions": {}}, _resume=True, _origin_task_id=task["request_id"])
                task["next_task_id"] = child_id
            task.update(status="SUCCESS", outcome="ConditionsConfirmed", detail="已核对本次会话条件，最多有效 5 分钟；没有授权或执行设备动作。")
        elif operation == "feedback":
            fb = app.store.feedback(owner, {"request_id": value["source_task_id"], "verdict": analysis["verdict"],
                "reason": analysis["reason"], "conditions": facts, "propose_rule": False})
            task.update(status="SUCCESS", outcome="FeedbackSaved", detail="已保存你核对过的反馈；没有自动形成永久规则，也没有改写原任务的执行结果。")
        elif operation == "rule":
            rule = app.store.rule_from_feedback(owner, value["source_task_id"])
            if rule["state"] == "CANDIDATE":
                rule = app.store.confirm_rule(owner, rule["id"], {"expected_version": rule["version"], "approved": True}, exclude_task=task["request_id"])
            elif rule["state"] != "CONFIRMED":
                raise AppError("原候选已被放弃，请重新说明需求。", 409, "STALE_RULE")
            task.update(status="SUCCESS", outcome="RuleConfirmed", confirmed_rule_id=rule["id"], detail="已确认有来源的条件规律。下次同条件同目标先询问；条件不适用时不会机械套用。")
        elif operation == "correction":
            source = app.store.task(owner, value["source_task_id"])
            target_text = {"ON": "开灯", "OFF": "关灯", "AUTO": "恢复自动"}[analysis["target"]]
            new = app.correct_task(identity, {"request_id": source["request_id"], "new_request_id": child_id,
                "text": f"今天{record['spec']['name']}先{target_text}，不要改我的习惯。", "conditions": facts}, _validated=True, _origin_task_id=task["request_id"])
            task.update(status="SUCCESS", outcome="CorrectionProposed", next_task_id=new["request_id"], detail="已核对修正需求并生成独立新计划。旧计划已冻结；设备动作仍须单独授权。")
