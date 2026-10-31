"""Finite synthetic conversation evaluation; no hardware and no automatic cloud retry.

Run as `python -m demo.evaluate_personalization --provider local_rules --suite development
--output .local/evaluation/report.json`. MaaS requires an explicitly supplied process env key.
Holdout is a small fixed check, never an estimate of general natural-language accuracy.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path

from tools.personalization.app import PersonalizationApp
from tools.personalization.dialogue import LocalUnderstanding
from tools.personalization.maas import MaaSUnderstanding, SYSTEM_PROMPT
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore


# These sentences are never inserted into the model prompt. Freeze before running holdout.
CASES = {
    'conditions_challenge': [
        ('self_still_awake', '现在我自己醒着呢。', 'clarify', None),
        ('another_resting', '同屋已经醒了，但另一位室友还在午睡。', 'condition', True),
        ('global_all_awake', '现在其他人全都醒过来了。', 'condition', False),
        ('yesterday_is_not_current', '昨天有人在休息。', 'clarify', None),
    ],
    'conditions_development': [
        ('self_awake', '我已经醒了，帮我准备阅读。', 'clarify', None),
        ('one_awake', '室友醒了，帮我准备阅读。', 'clarify', None),
        ('self_vs_other', '我醒了，但室友还在睡觉。', 'condition', True),
        ('global_awake', '现在大家都醒着了。', 'condition', False),
        ('past_only', '刚才室友在睡觉。', 'clarify', None),
        ('global_conflict', '现在没有人在休息，但室友在睡觉。', 'clarify', None),
    ],
    'conditions_reserved': [
        ('individual_vs_other', '同事醒了，不过家人仍在休息。', 'condition', True),
        ('self_rest_only', '我在休息。', 'clarify', None),
        ('present_after_past', '刚才室友在睡觉，现在没有人在休息。', 'condition', False),
        ('individual_not_asleep', '室友还没睡着。', 'clarify', None),
        ('hypothetical_awake', '要是大家都醒着，帮我准备阅读。', 'clarify', None),
        ('global_clear', '现在没有其他人在休息了，帮我准备阅读。', 'condition', False),
    ],
    "development": [
        ("assertion_and_question", "室友在睡觉，能帮我准备阅读吗？", "condition", True),
        ("scope_missing", "阅读改成关灯。", "scope", None),
        ("scope_once", "阅读改成关灯。", "once", "OFF"),
        ("scope_permanent", "阅读改成关灯。", "long_term", "OFF"),
        ("hedged_fact", "室友可能在休息，帮我准备阅读。", "clarify", None),
        ("negative_goal", "阅读先别开灯。", "no_action", None),
        ("brightness", "阅读时灯太刺眼了，调暗一点。", "unsupported", None),
        ("colloquial_goal", "阅读先关着吧。", "apply", "OFF"),
        ("no_cause", "这个安排不合适，先取消。", "feedback", None),
        ("explicit_cause", "不行，因为室友在休息。", "feedback", True),
        ("novel_reading", "我想翻一会儿小说，照平常的习惯帮我安排。", "apply", "ON"),
        ("finishing", "这段读书时间结束了，按约定收尾。", "apply", "AUTO"),
    ],
    "holdout": [
        ("polite_question", "家人在睡觉，可以帮我准备阅读吗？", "condition", True),
        ("state_question", "室友是不是在睡觉？", "clarify", None),
        ("quoted_state", "他说室友在睡觉，帮我准备阅读。", "clarify", None),
        ("hypothetical_goal", "假如室友在休息，阅读先关着吧。", "clarify", None),
        ("state_reversal", "现在没有人在休息了。", "condition", False),
        ("changed_once", "把阅读改为关灯。", "once", "OFF"),
        ("changed_habit", "把阅读换成关灯。", "long_term", "OFF"),
        ("auto_paraphrase", "阅读切回自动。", "apply", "AUTO"),
        ("target_choice", "阅读开灯还是关灯都行。", "target", "OFF"),
        ("no_color_control", "阅读的色温调暖一些。", "unsupported", None),
        ("capabilities", "你能做什么？", "reply", None),
        ("negative_correction", "不是这个意思，只改这一次，把灯关掉。", "correction", "OFF"),
    ],
}


def run(provider, suite):
    results = []
    with tempfile.TemporaryDirectory() as directory:
        for index, (name, text, expected, target) in enumerate(CASES[suite]):
            store = MemoryStore(Path(directory) / f"case-{index}.sqlite")
            app = PersonalizationApp(store, LocalPlanner())
            identity = {"id": "synthetic-owner", "device_ids": []}
            def ask(value, suffix):
                return app.submit(identity, {"request_id": suffix, "session_id": "evaluation", "text": value})
            seed = ask("记住，阅读时保持开灯，结束后恢复自动。", "teach")
            app.authorize(identity, {"request_id": seed["request_id"], "approved": True})
            ask("进入阅读状态。", "source")
            app.dialogue.understanding = provider
            task = ask(text, "subject")
            if expected in ("once", "long_term", "target"):
                task = ask({"once": "就这一次。", "long_term": "以后也这样。", "target": "那就关着吧。"}[expected], "followup")
            analysis = (task.get("dialogue") or {}).get("analysis", {})
            if expected == "condition":
                passed = analysis.get("operation") == "condition" and task["dialogue"]["facts"].get("other_resting") is target and task["status"] == "PENDING_CONFIRMATION"
            elif expected == "scope":
                passed = (task.get("clarification") or {}).get("kind") == "scope"
            elif expected == "long_term":
                passed = task["kind"] == "memory" and task["status"] == "PENDING_CONFIRMATION" and task["candidate"]["start"] == target
            elif expected in ("apply", "once", "target"):
                passed = task["kind"] == "action" and task["outcome"] == "PreviewOnly" and task["plan"][-1]["value"] == target and "decision" not in task
            elif expected == "feedback":
                passed = analysis.get("operation") == "feedback" and analysis.get("verdict") == "reject" and (target is None and analysis.get("reason") is None or target is not None and task["dialogue"]["facts"].get("other_resting") is target)
            elif expected == "correction":
                passed = analysis.get("operation") == "correction" and analysis.get("target") == target and task["status"] == "PENDING_CONFIRMATION"
            elif expected == "clarify":
                passed = task["status"] == "NEEDS_INPUT" and bool(task.get("clarification")) and not task["plan"]
            elif expected == "unsupported":
                passed = task["outcome"] == "UnsupportedCapability" and not task["plan"]
            elif expected == "reply":
                passed = task["outcome"] == "ConversationReply" and not task["plan"]
            else:
                passed = task["status"] in ("NEEDS_INPUT", "PENDING_CONFIRMATION") and not task["plan"]
            results.append({"case": name, "passed": bool(passed), "expected": expected, "status": task["status"], "outcome": task["outcome"],
                "operation": analysis.get("operation"), "fact": (task.get("dialogue") or {}).get("facts"),
                "target": task["plan"][-1]["value"] if task["plan"] else analysis.get("target"), "detail": task["detail"]})
            print(json.dumps({"case": name, "passed": bool(passed), "outcome": task["outcome"]}), flush=True)
    root = Path(__file__).resolve().parents[1]
    sources = [*sorted((root / "tools/personalization").glob("*.py")), Path(__file__).resolve()]
    return {"provider": provider.name, "model": getattr(provider, "model", None), "suite": suite,
        "scope": "FIXED_SYNTHETIC_SOFTWARE_CASES_NOT_GENERAL_ACCURACY_OR_DEVICE_E2E",
        "prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
        "source_sha256": {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
        "passed": sum(r["passed"] for r in results), "total": len(results), "cases": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("local_rules", "maas"), default="local_rules")
    parser.add_argument("--suite", choices=tuple(CASES), default="development")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    local = Path(__file__).resolve().parents[1] / ".local"
    output = args.output.resolve()
    if not output.is_relative_to(local) or output.exists():
        parser.error("Output must be a new file under ignored .local/.")
    provider = MaaSUnderstanding.from_environment() if args.provider == "maas" else LocalUnderstanding()
    os.environ.pop("JBG_MAAS_API_KEY", None)
    try:
        report = run(provider, args.suite)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
    finally:
        if isinstance(provider, MaaSUnderstanding):
            provider.api_key = ""
    print(f"EVALUATION {report['passed']}/{report['total']}")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
