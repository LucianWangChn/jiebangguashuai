"""Deterministic, source-linked applicability checks. No inferred reasons or identities."""
from __future__ import annotations

import hashlib
import json

from .domain import now
from .learning import condition_state
from .reasoning import comparison, attach_review


def policy_token(inputs: list[dict]) -> str:
    return hashlib.sha256(json.dumps(inputs, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def assess(store, owner: str, task: dict) -> bool:
    inputs = store.policy_inputs(owner, task)
    task["policy_token"] = policy_token(inputs)
    target = task["plan"][-1]["value"]
    task["retrieval"] = []
    blocked = False
    for item in inputs:
        state, reason_code = comparison(item, target, task.get("conditions", {}))
        enforced = item["confirmed"] and state != "EXCLUDED"
        use = {**item, "condition_state": state, "reason_code": reason_code, "use": "CLARIFY" if enforced else "EXCLUDED" if state == "EXCLUDED" else "REFERENCE_ONLY"}
        task["retrieval"].append(use)
        source_label = {"rule": "条件规律", "episode": "历史经历", "agreement": "共同约定"}[item["source_type"]]
        state_label = {"MATCH": "符合", "EXCLUDED": "不适用", "UNKNOWN": "未知"}[state]
        use_label = {"CLARIFY": "先澄清，不执行", "EXCLUDED": "本次排除", "REFERENCE_ONLY": "仅供参考，不作为长期规则"}[use["use"]]
        task["trace"].append({"stage": "retrieval", "detail": f"{source_label}第 {item['version']} 版：条件{state_label}，{use_label}。"})
        if enforced:
            blocked = True
            if "expires_at" in item:
                task["expires_at"] = min(task["expires_at"], item["expires_at"])
    task["executable"] = not blocked
    if blocked:
        issue = "CONDITION_UNKNOWN" if any(r["use"] == "CLARIFY" and r["condition_state"] == "UNKNOWN" for r in task["retrieval"]) else "CONFIRMED_CONSTRAINT"
        task["corrections"] = [{"attempt": 1, "issue": issue, "before_plan": task["plan"], "after_plan": [],
                                "status": "STOPPED_FOR_INPUT", "at": now(), "basis": [r["source_id"] for r in task["retrieval"] if r["use"] == "CLARIFY"],
                                "authorization": "NEW_PLAN_REQUIRED", "result": "NOT_EXECUTED"}]
        task["trace"].append({"stage": "correction", "detail": "发现条件缺失或已确认约定冲突，已冻结候选动作；等待明确条件或修正需求，再生成新计划。"})
        task.update(status="NEEDS_INPUT", outcome=issue, detail="这个目标受到你确认的经验或共同空间约定限制。请核对是否有人休息，或修正本次目标；原计划不会执行。")
        attach_review(task, inputs)
    return not blocked
