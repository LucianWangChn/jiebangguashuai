from __future__ import annotations

import hashlib
import json
import re
import threading

from .domain import AppError, decision, describe, identifier, now, scene_name, spec, steps
from .graph import memory_graph
from .store import MemoryStore
from .upstream import fresh_snapshot, matches
from .learning import conditions
from .policy import assess, policy_token
from .dialogue_flow import DialogueFlow, acknowledgement
from .conversation import ConversationFlow
from .turns import TurnFlow
from .condition_scope import mentions_state
from .provenance import capture
from .planner import explicit_scene_request


class PersonalizationApp:
    def __init__(self, store: MemoryStore, planner, upstream=None, understanding=None) -> None:
        self.store, self.planner, self.upstream = store, planner, upstream
        self.lock = threading.RLock()
        self.identity_catalog = {}
        self.dialogue = DialogueFlow(self, understanding)
        self.conversation = ConversationFlow(self)
        self.turns = TurnFlow(self)
        self.habits = None
        if self.mode == 'virtual_home':
            from .habits import HouseholdHabits
            self.habits = HouseholdHabits(self, self.upstream)

    @property
    def mode(self) -> str:
        return getattr(self.upstream, "execution_mode", "product_agent") if self.upstream else "preview"

    @staticmethod
    def _principal(identity: dict, body: dict) -> str:
        owner = identifier(identity["id"])
        if "principal" in body and body["principal"] != owner:
            raise AppError("请求身份与登录身份不一致。", 403, "PRINCIPAL_MISMATCH")
        return owner

    @staticmethod
    def device(identity: dict, device_id: str) -> str:
        if device_id not in identity.get("device_ids", []):
            raise AppError("设备不存在或不在当前账号范围内。", 404, "NOT_FOUND")
        return identifier(device_id)

    def _task(self, request_id: str, device_id: str) -> dict:
        return {"request_id": request_id, "device_id": device_id, "status": "RUNNING", "detail": "正在生成计划。",
                "outcome": None, "snapshot": None, "kind": "conversation", "plan": [], "memory": {},
                "trace": [{"stage": "identity", "detail": "已确认当前账号范围。"}], "candidate": None,
                "planner": self.planner.name, "execution_mode": self.mode, "expires_at": now() + 300}

    def submit(self, identity: dict, body: dict, *, _resume: bool = False, _origin_task_id: str | None = None, _simulation: dict | None = None) -> dict:
        if not isinstance(body, dict) or set(body) - {"request_id", "session_id", "text", "principal", "device_id", "conditions", "reply_to", "clarification", "resume_from"}:
            raise AppError("请求字段无效。")
        owner = self._principal(identity, body)
        request_id, session = identifier(body.get("request_id")), identifier(body.get("session_id", "default"))
        text = body.get("text")
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 2000:
            raise AppError("请输入 1–2000 个字符。")
        device_id = body.get("device_id", "")
        if not isinstance(device_id, str):
            raise AppError("设备标识无效。")
        if device_id:
            self.device(identity, device_id)
        elif len(identity.get("device_ids", [])) == 1:
            device_id = identity["device_ids"][0]
        facts = conditions(body.get("conditions", {}))
        if self.habits and not _resume and not _origin_task_id:
            routine = self.habits.submit(identity, body, simulation=_simulation)
            if routine is not None:
                return routine
        reply_to = identifier(body["reply_to"]) if "reply_to" in body else None
        fingerprint_input = {"text": text, "session": session, "device": device_id, "conditions": facts, "reply_to": reply_to}
        provenance = capture(text, derived=_origin_task_id, simulation=_simulation)
        if _simulation is not None:
            fingerprint_input['simulation'] = _simulation
        if "clarification" in body:
            fingerprint_input["clarification"] = body["clarification"]
        if "resume_from" in body:
            fingerprint_input["resume_from"] = body["resume_from"]
        fingerprint = hashlib.sha256(json.dumps(fingerprint_input, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self.lock:
            previous = self.store.latest_turn(owner, session)
            source = self.store.task(owner, reply_to) if reply_to else self.store.latest_action(owner, session)
            if reply_to and (source.get("session_id") != session or source.get("kind") != "action"):
                raise AppError("引用任务不在当前会话范围内。", 404, "NOT_FOUND")
            pending = self.store.pending_dialogue(owner, session) if acknowledgement(text) is not None else None
            task = self._task(request_id, device_id)
            existing = self.store.reserve(owner, task, fingerprint, session, pending["request_id"] if pending else _origin_task_id)
            if existing:
                return existing
            task["session_id"] = session
            task.update(conditions=facts, condition_at=now(), retrieval=[], corrections=[])
            def persist():
                # Save evidence for relevant work, not an unrestricted chat transcript.
                if task['kind'] in ('action', 'memory', 'dialogue', 'forget'):
                    task['provenance'] = provenance
                return self.store.put_task(owner, task)
            try:
                records = self.store.list(owner)
                context = self.store.context(owner, session)
                scene_request = 'clarification' not in body and explicit_scene_request(text, records)
                reviewing = text.strip(" \n，。！？,.!?") == "先核对当前休息情况" and previous and (previous.get("clarification") or {}).get("kind") == "policy"
                if not _resume and not reviewing and not scene_request and mentions_state(text) and not re.search(r"记住|以后|每次|今后|长期", text):
                    self.store.clear_conditions(owner, session)
                if not _resume and self.turns.intercept(identity, body, task, records, context, source, previous):
                    return persist()
                if not _resume and not scene_request and self.conversation.intercept(identity, body, task, records, context, source, previous):
                    return persist()
                if not _resume and not scene_request and self.dialogue.intercept(identity, text, task, records, context, source, pending):
                    return persist()
                # Provider session identifiers are salted by owner; user-supplied session IDs cannot cross accounts.
                provider_session = hashlib.sha256((owner + ":" + session).encode()).hexdigest()
                answer = decision(self.planner.plan(text, records, context, provider_session))
                task["trace"].append({"stage": "planning", "detail": "已完成本地受限语法解析。" if self.planner.name == "local_rules" else "已收到 AgentArts 计划并检查结构。"})
                self._interpret(owner, text, answer, records, context, task)
            except AppError as exc:
                task.update(status="NEEDS_INPUT", detail=str(exc), outcome=exc.code)
            except Exception:
                task.update(status="UNKNOWN", detail="本次处理未完成；没有自动重试。", outcome="INTERNAL_ERROR")
            return persist()

    def _interpret(self, owner: str, text: str, answer: dict, records: list[dict], context: dict | None, task: dict) -> None:
        intent = answer["intent"]
        record = next((r for r in records if r["spec"]["name"].casefold() == answer["scene_name"].casefold()), None)
        if record:
            task["memory"] = record
        if intent == "clarify":
            # Model-generated prose is not an execution result. It is never forwarded as SUCCESS.
            task.update(status="NEEDS_INPUT", detail="本次不控制设备，长期场景保持不变。" if answer["temporary"] else (answer["reply"] if self.planner.name == "local_rules" else "需要澄清场景或目标；没有执行动作。"), outcome="NeedsInput")
            if not answer["temporary"] and not re.search(r"不要|不许|取消|先等等|等一下|别开|别关", text):
                self.conversation.explain(task, text, records, context)
            return
        if intent == "query":
            task.update(status="SUCCESS", detail=(f"你确认的「{record['spec']['name']}」：{describe(record['spec'])}。" if record else f"当前保存了 {len(records)} 个场景，可以在右侧查看和管理。"), outcome="MemoryRead")
            return
        if intent in ("teach", "correct"):
            if answer["temporary"] or not re.search(r"记住|以后|今后|每次|长期", text) or re.search(r"不要记住|不要保存|别记住|不保存", text):
                raise AppError("没有明确的长期保存意图；未改动记忆。")
            if intent == "correct" and not record:
                raise AppError("找不到要纠正的场景，请明确场景名称。")
            name = scene_name(answer["scene_name"])
            if not record and "start" not in answer["patch"]:
                raise AppError("请明确开始时保持开灯、保持关灯或自动控制。")
            candidate = {**(record["spec"] if record else {"name": name, "end": "ASK", "reply_style": "normal"}), **answer["patch"]}
            task.update(status="PENDING_CONFIRMATION", kind="memory", candidate=spec(candidate), expected_version=record["version"] if record else 0,
                        detail=f"准备{'更新' if record else '记住'}「{name}」：{describe(candidate)}。请确认保存。", outcome="PendingConfirmation")
            return
        if intent == "forget":
            if not re.search(r"忘掉|忘记|删除|清除", text) or not record:
                raise AppError("请明确要删除的已保存场景。")
            task.update(status="PENDING_CONFIRMATION", kind="forget", expected_version=record["version"],
                        detail=f"删除「{record['spec']['name']}」后，后续计划不再采用它。请确认。", outcome="PendingConfirmation")
            return
        if record and record['spec'].get('type') == 'household':
            task.update(status='NEEDS_INPUT', outcome='RoutineNeedsInput', detail='这是多设备习惯。使用时可以说「我'+record['spec']['trigger']+'了」；修改时请重新说明这个习惯的完整设备目标。')
            return
        if not record or not record["enabled"]:
            raise AppError("没有找到启用的对应场景。请先教学、确认保存，或重新启用。")
        action_text = re.sub(r"(?:不要|别|不)(?:更改|修改|改变|改)(?:我的)?(?:习惯|偏好|长期记忆)", "", text)
        if re.search(r"不要(?:开|关|控制|执行|切换|恢复)|别(?:开|关|控制)|取消|等一下|先等等|只是拿|只想听|不改变设备", action_text):
            raise AppError("本次包含停止或否定动作要求，没有发送设备动作。")
        if answer["temporary"] and not re.search(r"今天|这次|本次|暂时|先|不要改|别改|不改", text):
            raise AppError("临时目标需要用户明确表达，不能由模型自行扩大。")
        self.store.remember_context(owner, task["session_id"], record["id"])
        if intent == "finish":
            ending = record["spec"]["end"]
            if ending != "AUTO":
                task.update(status="NEEDS_INPUT", detail="场景已结束。按照你的设置，本次先询问目标，不自动改变设备状态。" if ending == "ASK" else "场景已结束，设备保持当前状态。", outcome="NoDeviceAction")
                return
            target = "AUTO"
        else:
            # Permanent changes only come through confirmed teaching, never through apply.
            if answer["patch"] and not answer["temporary"]:
                raise AppError("本次计划试图修改偏好，请明确是仅本次还是长期纠正。")
            target = answer["patch"].get("start", record["spec"]["start"])
            if answer["temporary"] and "start" not in answer["patch"]:
                raise AppError("请明确本次临时目标。长期偏好没有变化。")
        task.update(kind="action", plan=steps(target), temporary=answer["temporary"], expected_version=record["version"])
        current = self.store.confirmed_conditions(owner, task["session_id"], record["id"])
        if current and "other_resting" not in task["conditions"]:
            task.update(conditions=current["conditions"], condition_at=current["confirmed_at"], condition_context=current)
            task["expires_at"] = min(task["expires_at"], current["expires_at"])
            task["trace"].append({"stage": "conditions", "detail": "采用本用户、本会话、本场景内刚核对的临时条件；原有效期不延长。"})
        task["trace"].append({"stage": "memory", "detail": f"采用你确认的「{record['spec']['name']}」第 {record['version']} 版。"})
        if answer["temporary"]:
            task["trace"].append({"stage": "exception", "detail": "本次目标临时覆盖，长期偏好不变。"})
        if not assess(self.store, owner, task):
            return
        if not self.upstream:
            detail = (f"「{record['spec']['name']}」计划已就绪。设备未连接，未执行。" if record["spec"]["reply_style"] == "brief"
                      else f"根据你确认的「{record['spec']['name']}」场景生成了计划。当前是本地预览，设备未连接，没有执行实体动作。")
            task.update(status="NEEDS_INPUT", detail=detail, outcome="PreviewOnly")
        elif not task["device_id"]:
            raise AppError("请为本次请求明确指定一台有权限的目标设备。")
        else:
            fresh_snapshot(self.upstream.snapshot(task["device_id"]), task["device_id"])
            task["trace"].append({"stage": "snapshot", "detail": "已取得当前设备的新鲜灯光状态。"})
            task.update(status="PENDING_AUTHORIZATION", detail="计划和设备范围已检查，等待你授权本次动作。", outcome="PendingAuthorization")

    def authorize(self, identity: dict, body: dict) -> dict:
        if not isinstance(body, dict) or set(body) - {"request_id", "approved", "principal"} or type(body.get("approved")) is not bool:
            raise AppError("确认请求无效。")
        owner = self._principal(identity, body)
        with self.lock:
            task = self.store.task(owner, identifier(body.get("request_id")))
            if self.habits and task['kind'] in ('routine_memory', 'appliance_action'):
                return self.habits.authorize(identity, body)
            approved = body["approved"]
            if "decision" in task:
                if task["decision"] != approved:
                    raise AppError("与已保存的确认决定冲突。", 409, "AUTHORIZATION_CONFLICT")
                return task
            if task["status"] not in ("PENDING_CONFIRMATION", "PENDING_AUTHORIZATION"):
                return task
            task["decision"] = approved
            if not approved:
                task.update(status="DENIED", detail="已取消，没有执行本次变更。", outcome="Denied")
                return self.store.put_task(owner, task)
            if task["expires_at"] <= now():
                task.update(status="DENIED", detail="计划已过期，请重新提交需求。", outcome="Expired")
                return self.store.put_task(owner, task)
            try:
                record = task["memory"]
                if record:
                    latest = self.store.get(owner, record["id"])
                    if latest["version"] != task["expected_version"] or (task["kind"] == "action" and not latest["enabled"]):
                        raise AppError("记忆已更新或停用，请重新生成计划。", 409, "STALE_MEMORY")
                if task["kind"] == "dialogue":
                    self.dialogue.confirm(identity, task)
                elif task["kind"] == "memory":
                    saved = self.store.save(owner, task["candidate"], "用户在应用中明确确认的场景配置", task["expected_version"])
                    self.store.remember_context(owner, task["session_id"], saved["id"])
                    task.update(status="SUCCESS", memory=saved, candidate=None, detail=f"已保存「{saved['spec']['name']}」第 {saved['version']} 版：{describe(saved['spec'])}。", outcome="MemorySaved")
                elif task["kind"] == "forget":
                    self.store.delete(owner, record["id"])
                    task.update(status="SUCCESS", memory={}, candidate=None, plan=[], trace=[], detail="已删除该场景，后续不再使用。", outcome="MemoryDeleted")
                else:
                    self.device(identity, task["device_id"])
                    self.store.check_condition_source(owner, task)
                    if task.get("policy_token") != policy_token(self.store.policy_inputs(owner, task)):
                        raise AppError("相关经验或共同约定已变化，请重新生成计划。", 409, "STALE_POLICY")
                    if not task.get("executable", False):
                        raise AppError("此计划已冻结，需修正并重新授权。", 409, "PLAN_FROZEN")
                    self._execute(owner, task)
            except AppError as exc:
                task.update(status="UNKNOWN" if task["status"] == "EXECUTING" else "DENIED", detail=str(exc), outcome=exc.code)
                if task["status"] == "UNKNOWN":
                    self._stop_correction(task, exc.code)
            except Exception:
                task.update(status="UNKNOWN", detail="本次结果尚不能确认，不自动重试。", outcome="INTERNAL_ERROR")
                self._stop_correction(task, "INTERNAL_ERROR")
            return self.store.put_task(owner, task)

    @staticmethod
    def _stop_correction(task: dict, issue: str):
        task.setdefault("corrections", []).append({"attempt": 1, "issue": issue, "before_plan": task["plan"], "after_plan": [],
            "basis": [task["request_id"]], "status": "STOPPED_NO_REPLAY", "authorization": "NOT_REUSED", "result": task["status"], "at": now()})
        task["trace"].append({"stage": "correction", "detail": "工具或回读未确认完成，已停止后续动作；保留原任务核查，不自动重放或回滚。"})

    def _execute(self, owner: str, task: dict) -> None:
        if self.upstream is None:
            raise AppError("本地预览不允许执行设备动作。")
        fresh_snapshot(self.upstream.snapshot(task["device_id"]), task["device_id"])
        task.update(status="EXECUTING", detail="正在执行已授权的虚拟家庭计划。" if self.mode == "virtual_home" else "正在通过 Product Agent 执行已授权计划。")
        self.store.put_task(owner, task)  # durable before any outbound mutation
        for index, step in enumerate(task["plan"]):
            child_id = "personal_" + hashlib.sha256(f"{owner}:{task['request_id']}:{index}".encode()).hexdigest()[:40]
            task["trace"].append({"stage": "tool", "detail": f"开始调用已授权步骤 {index + 1}。"})
            self.store.put_task(owner, task)
            result = self.upstream.execute(child_id, task["device_id"], owner, step["text"])
            if result.get("request_id") != child_id or result.get("device_id") != task["device_id"]:
                raise AppError("上游响应身份不一致；已停止后续步骤。", 502, "UPSTREAM_UNKNOWN")
            task.setdefault("tool_results", []).append({"request_id": child_id, "status": result.get("status"), "snapshot": result.get("snapshot")})
            if result.get("status") != "SUCCESS":
                task.update(status="FAILED" if result.get("status") in ("FAILED", "DENIED", "NEEDS_INPUT") else "UNKNOWN",
                            detail="上游没有确认本步骤完成，已停止后续步骤，不自动重试。", outcome="UpstreamIncomplete")
                self._stop_correction(task, "TOOL_INCOMPLETE")
                return
            observed = fresh_snapshot(result.get("snapshot") or {}, task["device_id"])
            if not matches(observed, step):
                raise AppError("上游回读与目标不一致；已停止后续步骤。", 502, "READBACK_MISMATCH")
            task["trace"].append({"stage": "readback", "detail": f"已确认设备报告 {step['kind']}={step['value']}。"})
            task["snapshot"] = result["snapshot"]
            self.store.put_task(owner, task)
        record = task["memory"]["spec"]
        detail = (f"已完成「{record['name']}」计划，并确认设备回读。" if record["reply_style"] == "brief"
                  else f"已完成「{record['name']}」的 {len(task['plan'])} 个授权步骤，并逐步核对设备报告的目标状态。")
        if self.mode == "virtual_home":
            detail = f"已完成「{record['name']}」的虚拟家庭计划，逐步回读一致。"
        task.update(status="SUCCESS", detail=detail, outcome="VerifiedVirtualState" if self.mode == "virtual_home" else "VerifiedReportedState")

    def memories(self, identity: dict) -> list[dict]:
        return self.store.list(identity["id"])

    def graph(self, identity: dict) -> dict:
        owner = identity["id"]
        with self.lock:
            return memory_graph(self.store.list(owner), self.store.learning(owner, limit=1000), self.store.relationships(owner))

    def give_feedback(self, identity: dict, body: dict) -> dict:
        with self.lock:
            return self.store.feedback(identity["id"], body)

    def propose_relationship(self, identity: dict, body: dict) -> dict:
        if not isinstance(body, dict):
            raise AppError("关系字段无效。")
        peer_id = body.get("peer_id")
        if not isinstance(peer_id, str) or peer_id not in self.identity_catalog:
            raise AppError("成员不存在。", 404, "NOT_FOUND")
        device = body.get("device_id")
        peer = self.identity_catalog[peer_id]
        if self.upstream:
            self.device(identity, device)
            self.device(peer, device)
        elif device != "":
            raise AppError("本地预览关系不绑定设备。")
        with self.lock:
            return self.store.propose_relationship(identity["id"], body)

    def correct_task(self, identity: dict, body: dict, *, _validated: bool = False, _origin_task_id: str | None = None) -> dict:
        if not isinstance(body, dict) or set(body) != {"request_id", "new_request_id", "text", "conditions"}:
            raise AppError("修正字段无效。")
        owner = identity["id"]
        with self.lock:
            old = self.store.task(owner, identifier(body["request_id"]))
            if old.get("kind") != "action" or old["status"] in ("EXECUTING", "UNKNOWN", "SUCCESS", "FAILED"):
                raise AppError("此任务须保留原结果供核查；不会重放或假定回滚。", 409, "CORRECTION_STOPPED")
            new_id = identifier(body["new_request_id"])
            if new_id == old["request_id"]:
                raise AppError("修正需独立的新任务标识。")
            facts = conditions(body["conditions"])
            if not isinstance(body["text"], str) or not 1 <= len(body["text"].strip()) <= 2000:
                raise AppError("修正需求需要 1–2000 字。")
            signature = hashlib.sha256(json.dumps([body["text"], facts], sort_keys=True).encode()).hexdigest()
            chain = old.get("correction_signatures", [])
            try:
                existing = self.store.task(owner, new_id)
            except AppError as exc:
                if exc.code != "NOT_FOUND":
                    raise
            else:
                if existing.get("corrects") == old["request_id"] and existing.get("correction_signatures", []) == chain + [signature]:
                    return existing
                raise AppError("修正标识已使用。", 409, "REQUEST_ID_CONFLICT")
            if len(chain) >= 2 or signature in chain:
                raise AppError("修正达到预算或出现循环，请开启新的明确请求。", 409, "CORRECTION_BUDGET")
            old.update(status="DENIED", executable=False, outcome="SupersededByCorrection", detail="旧计划已冻结，修正将生成新计划并重新校验及授权。")
            self.store.put_task(owner, old)
            task = self.submit(identity, {"request_id": new_id, "session_id": old["session_id"], "text": body["text"],
                                          "device_id": old["device_id"], "conditions": facts}, _resume=_validated, _origin_task_id=_origin_task_id)
            task.update(corrects=old["request_id"], correction_signatures=chain + [signature])
            task["corrections"].append({"attempt": len(chain) + 1, "issue": "USER_CORRECTION", "before_plan": old["plan"],
                                         "after_plan": task["plan"], "basis": [old["request_id"]], "status": "REVALIDATED",
                                         "authorization": "REQUIRED", "result": "NOT_EXECUTED", "at": now()})
            task["trace"].append({"stage": "correction", "detail": f"已根据你的修正替代旧计划，这是第 {len(chain) + 1}/2 次修正；旧授权不继承。"})
            return self.store.put_task(owner, task)

    def change_alias(self, identity: dict, record_id: str, body: dict, remove: bool = False) -> dict:
        if not isinstance(body, dict) or set(body) != {"phrase", "expected_version"}:
            raise AppError("关联请求字段无效。")
        with self.lock:
            return self.store.change_alias(identity["id"], identifier(record_id), body["phrase"], body["expected_version"], remove)

    def delete_memory(self, identity: dict, record_id: str) -> None:
        with self.lock:
            self.store.delete(identity["id"], identifier(record_id))

    def toggle_memory(self, identity: dict, record_id: str, body: dict) -> dict:
        if set(body) != {"enabled", "expected_version"}:
            raise AppError("停用请求字段无效。")
        with self.lock:
            return self.store.toggle(identity["id"], identifier(record_id), body["enabled"], body["expected_version"])
