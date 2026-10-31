"""Conversation regressions: continuation must preserve intent, isolation and grants."""
from __future__ import annotations

import tempfile
import unittest
import json
import hashlib
from pathlib import Path
from unittest.mock import patch

from demo.tests.test_personalization import FakeProductAgent
import demo.tests.test_personalization as http_fixture
from tools.personalization.app import PersonalizationApp
from tools.personalization.dialogue import LocalUnderstanding, proposal, validate_proposal
from tools.personalization.domain import AppError
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore


class UnderstandingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = MemoryStore(Path(self.temp.name) / "memory.sqlite")
        self.upstream = FakeProductAgent()
        self.app = PersonalizationApp(self.store, LocalPlanner(), self.upstream)
        self.user = {"id": "owner", "device_ids": ["test-light"]}
        self.index = 0
        self.scene = self.confirm(self.ask("记住，阅读时保持开灯，结束后恢复自动。"))["memory"]
        self.ask("进入阅读状态。")

    def tearDown(self):
        self.temp.cleanup()

    def ask(self, text, **extra):
        self.index += 1
        return self.app.submit(self.user, {"request_id": "u" + str(self.index), "session_id": "conversation", "text": text, **extra})

    def confirm(self, task):
        return self.app.authorize(self.user, {"request_id": task["request_id"], "approved": True})

    def choose(self, parent, option, **extra):
        label = next(o["label"] for o in parent["clarification"]["options"] if o["id"] == option)
        return self.ask(label, clarification={"request_id": parent["request_id"], "option_id": option}, **extra)

    def test_scope_short_answer_preserves_target_without_changing_habit(self):
        parent = self.ask("阅读改成关灯。")
        self.assertEqual(parent["clarification"]["kind"], "scope")
        task = self.ask("就这一次。")
        self.assertEqual(task["status"], "PENDING_AUTHORIZATION")
        self.assertEqual(task["plan"][-1]["value"], "OFF")
        self.assertEqual(self.store.get("owner", self.scene["id"])["spec"]["start"], "ON")
        self.assertEqual(self.upstream.calls, [])

    def test_permanent_choice_requires_separate_memory_confirmation(self):
        task = self.choose(self.ask("阅读改成关灯。"), "long_term")
        self.assertEqual((task["kind"], task["status"]), ("memory", "PENDING_CONFIRMATION"))
        self.assertEqual(self.store.get("owner", self.scene["id"])["spec"]["start"], "ON")
        self.confirm(task)
        self.assertEqual(self.store.get("owner", self.scene["id"])["spec"]["start"], "OFF")
        self.assertEqual(self.upstream.calls, [])

    def test_choice_cannot_approve_device_plan(self):
        task = self.choose(self.ask("阅读改成关灯。"), "once")
        self.assertNotIn("decision", task)
        self.assertEqual(self.upstream.calls, [])
        self.assertEqual(self.ask("确认。")["outcome"], "NoPendingDialogue")
        self.assertEqual(self.confirm(task)["status"], "DENIED")

    def test_choice_is_idempotent_and_payload_bound(self):
        parent = self.ask("阅读改成关灯。")
        task = self.choose(parent, "once")
        body = {"request_id": task["request_id"], "session_id": "conversation", "text": "只改这一次", "clarification": {"request_id": parent["request_id"], "option_id": "once"}}
        self.assertEqual(self.app.submit(self.user, body), task)
        with self.assertRaises(AppError):
            self.app.submit(self.user, {**body, "clarification": {"request_id": parent["request_id"], "option_id": "long_term"}})

    def test_existing_v03_request_fingerprint_survives_upgrade(self):
        body = {"request_id": "legacy", "session_id": "conversation", "text": "进入阅读状态。"}
        legacy = self.app._task(body["request_id"], "test-light")
        legacy.update(session_id="conversation", status="UNKNOWN", detail="历史任务，不重放。")
        fingerprint = hashlib.sha256(json.dumps({"text": body["text"], "session": body["session_id"], "device": "test-light", "conditions": {}, "reply_to": None}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        self.store.reserve("owner", legacy, fingerprint, "conversation")
        self.assertEqual(self.app.submit(self.user, body), legacy)
        self.assertEqual(self.upstream.calls, [])

    def test_null_choice_is_not_a_valid_selection(self):
        self.assertEqual(self.ask("你好。", clarification=None)["outcome"], "INVALID_REQUEST")

    def test_superseded_choice_is_rejected(self):
        parent = self.ask("阅读改成关灯。")
        self.ask("你好。")
        self.assertEqual(self.choose(parent, "once")["outcome"], "STALE_CLARIFICATION")
        self.assertEqual(self.upstream.calls, [])

    def test_short_answer_after_new_topic_does_not_reuse_old_scope(self):
        self.ask("阅读改成关灯。")
        self.ask("你好。")
        self.assertEqual(self.ask("就这一次。")["outcome"], "NoClarification")

    def test_expired_choice_is_rejected(self):
        parent = self.ask("阅读改成关灯。")
        parent["expires_at"] = 1
        self.store.put_task("owner", parent)
        self.assertEqual(self.choose(parent, "once")["outcome"], "STALE_CLARIFICATION")

    def test_changed_memory_invalidates_choice(self):
        parent = self.ask("阅读改成关灯。")
        self.store.toggle("owner", self.scene["id"], False, self.scene["version"])
        self.assertEqual(self.choose(parent, "once")["outcome"], "STALE_MEMORY")

    def test_deleted_memory_removes_choices_and_history_name(self):
        parent = self.ask("阅读改成关灯。")
        self.store.delete("owner", self.scene["id"])
        self.assertIsNone(self.store.task("owner", parent["request_id"])["clarification"])
        self.assertFalse(any(t["scene_name"] == "阅读" for t in self.store.recent_turns("owner", "conversation", exclude="none")))
        self.assertEqual(self.choose(parent, "once")["outcome"], "STALE_CLARIFICATION")

    def test_choice_cannot_cross_session(self):
        parent = self.ask("阅读改成关灯。")
        task = self.app.submit(self.user, {"request_id": "other", "session_id": "other", "text": "只改这一次", "clarification": {"request_id": parent["request_id"], "option_id": "once"}})
        self.assertEqual(task["outcome"], "STALE_CLARIFICATION")

    def test_choice_cannot_cross_owner(self):
        parent = self.ask("阅读改成关灯。")
        task = self.app.submit({"id": "other", "device_ids": ["test-light"]}, {"request_id": "other", "session_id": "conversation", "text": "只改这一次", "clarification": {"request_id": parent["request_id"], "option_id": "once"}})
        self.assertEqual(task["outcome"], "STALE_CLARIFICATION")

    def test_choice_cannot_change_device(self):
        parent = self.ask("阅读改成关灯。")
        self.user["device_ids"].append("other-light")
        self.assertEqual(self.choose(parent, "once", device_id="other-light")["outcome"], "STALE_CLARIFICATION")

    def test_choice_label_and_id_must_agree(self):
        parent = self.ask("阅读改成关灯。")
        task = self.ask("以后也这样", clarification={"request_id": parent["request_id"], "option_id": "once"})
        self.assertEqual(task["outcome"], "INVALID_CLARIFICATION")

    def test_action_question_does_not_erase_separate_fact(self):
        parent = self.ask("室友在睡觉，能帮我准备阅读吗？")
        self.assertEqual(parent["dialogue"]["facts"], {"other_resting": True})
        child = self.store.task("owner", self.confirm(parent)["next_task_id"])
        self.assertEqual(child["status"], "PENDING_AUTHORIZATION")
        self.assertTrue(child["conditions"]["other_resting"])
        self.assertEqual(self.upstream.calls, [])

    def test_status_question_remains_unknown_until_reviewed(self):
        task = self.ask("室友在睡觉吗？")
        self.assertEqual(task["clarification"]["kind"], "condition")
        review = self.choose(task, "resting")
        self.assertEqual(review["status"], "PENDING_CONFIRMATION")
        self.assertIsNone(self.store.confirmed_conditions("owner", "conversation", self.scene["id"]))
        self.confirm(review)
        self.assertTrue(self.store.confirmed_conditions("owner", "conversation", self.scene["id"])["conditions"]["other_resting"])

    def test_hedged_or_quoted_facts_cannot_be_smuggled_into_action(self):
        for text in ("室友可能在睡觉，帮我准备阅读。", "如果室友在睡觉，先关着吧。", "他说室友在睡觉，准备阅读。", "室友在睡觉吗？"):
            with self.subTest(text=text):
                self.assertEqual(self.ask(text)["clarification"]["kind"], "condition")
                with self.assertRaises(AppError):
                    validate_proposal(proposal("condition", facts=[{"key": "other_resting", "value": True, "quote": text}]), text)
        self.assertEqual(self.upstream.calls, [])

    def test_conflicting_targets_offer_choices(self):
        task = self.ask("阅读开灯还是关灯都行。")
        self.assertEqual(task["clarification"]["kind"], "target")
        child = self.ask("那就关着吧。")
        self.assertEqual(child["plan"][-1]["value"], "OFF")
        self.assertEqual(child["status"], "PENDING_AUTHORIZATION")

    def test_colloquial_target_never_updates_permanent_memory(self):
        for text, target in (("阅读先关着吧。", "OFF"), ("阅读让灯亮起来。", "ON"), ("阅读切回自动。", "AUTO")):
            with self.subTest(text=text):
                task = self.ask(text)
                self.assertEqual(task["plan"][-1]["value"], target)
                self.assertEqual(task["status"], "PENDING_AUTHORIZATION")
        self.assertEqual(self.store.get("owner", self.scene["id"])["spec"], self.scene["spec"])

    def test_negated_goal_is_not_inverted(self):
        for text in ("不要让灯亮起来。", "阅读先别开灯。", "阅读不要关灯。"):
            with self.subTest(text=text):
                self.assertNotEqual(self.ask(text)["status"], "PENDING_AUTHORIZATION")
        self.assertEqual(self.upstream.calls, [])

    def test_unsupported_goal_is_not_substituted(self):
        for text in ("阅读时太刺眼了。", "把灯调暗一点。", "阅读亮度调到一半。", "阅读调一下色温。"):
            with self.subTest(text=text):
                self.assertEqual(self.ask(text)["outcome"], "UnsupportedCapability")
        self.assertEqual(self.upstream.calls, [])

    def test_greeting_and_capabilities_are_grounded_backend_replies(self):
        self.assertEqual(self.ask("你好。")["outcome"], "ConversationReply")
        task = self.ask("你能做什么？")
        self.assertEqual(task["outcome"], "ConversationReply")
        self.assertIn("分别确认", task["detail"])
        self.assertEqual(self.upstream.calls, [])

    def test_clarification_survives_restart_without_replaying_action(self):
        parent = self.ask("阅读改成关灯。")
        self.app = PersonalizationApp(MemoryStore(self.store.path), LocalPlanner(), self.upstream)
        self.assertEqual(self.choose(parent, "once")["status"], "PENDING_AUTHORIZATION")
        self.assertEqual(self.upstream.calls, [])

    def test_recent_context_is_bounded_and_contains_no_identity_or_free_text(self):
        for _ in range(9):
            self.ask("你好。")
        turns = self.store.recent_turns("owner", "conversation", exclude="none")
        self.assertEqual(len(turns), 6)
        self.assertTrue(all(set(t) == {"kind", "status", "outcome", "scene_name", "clarification_kind"} for t in turns))
        self.assertEqual(self.store.recent_turns("other", "conversation", exclude="none"), [])
        self.assertEqual(self.store.recent_turns("owner", "other", exclude="none"), [])

    def test_provider_failure_does_not_leave_old_condition_active(self):
        self.confirm(self.ask("室友在睡觉。"))
        class Broken:
            name = "fixture"
            def analyze(self, *args):
                raise AppError("理解服务未完成。", 502, "UNDERSTANDING_FAILED")
        self.app.dialogue.understanding = Broken()
        self.assertEqual(self.ask("室友可能已经醒了。")["outcome"], "UNDERSTANDING_FAILED")
        self.assertIsNone(self.store.confirmed_conditions("owner", "conversation", self.scene["id"]))

    def test_unknown_named_scene_does_not_edit_current_scene(self):
        task = self.ask("专注改成关灯。")
        self.assertEqual(task["clarification"]["kind"], "scene")
        self.assertEqual(task["memory"], {})
        scope = self.choose(task, self.scene["id"])
        self.assertEqual(scope["clarification"]["kind"], "scope")
        self.assertEqual(self.upstream.calls, [])

    def test_scene_choice_rechecks_version_and_deletion(self):
        parent = self.ask("专注改成关灯。")
        self.store.toggle("owner", self.scene["id"], False, self.scene["version"])
        self.assertEqual(self.choose(parent, self.scene["id"])["outcome"], "STALE_MEMORY")
        self.store.delete("owner", self.scene["id"])
        self.assertIsNone(self.store.task("owner", parent["request_id"])["clarification"])

    def test_new_shapes_match_schema_and_injected_authority_is_rejected(self):
        from jsonschema import Draft202012Validator
        schema = json.loads((Path(__file__).resolve().parents[2] / "book/contracts/personalization.schema.json").read_text(encoding="utf-8"))
        parent = self.ask("阅读改成关灯。")
        Draft202012Validator({**schema, "$ref": "#/$defs/clarification"}).validate(parent["clarification"])
        choice = {"request_id": parent["request_id"], "option_id": "once"}
        request = {"request_id": "schema", "text": "只改这一次", "clarification": choice}
        Draft202012Validator({**schema, "$ref": "#/$defs/request"}).validate(request)
        bad = self.ask("只改这一次", clarification={**choice, "approved": True})
        self.assertEqual(bad["outcome"], "INVALID_REQUEST")
        self.assertEqual(self.upstream.calls, [])


class UnderstandingHttpTests(unittest.TestCase):
    setUp = http_fixture.PersonalizationHttpTests.setUp
    tearDown = http_fixture.PersonalizationHttpTests.tearDown
    def request(self, *args, **kwargs):
        code, headers, raw = http_fixture.PersonalizationHttpTests.request(self, *args, **kwargs)
        return code, json.loads(raw.decode("utf-8")), headers

    def seed(self):
        _, taught, _ = self.request("/api/v1/requests", "POST", {"request_id": "teach", "session_id": "http", "text": "记住，阅读时保持开灯。"})
        self.request("/api/v1/authorizations", "POST", {"request_id": taught["request_id"], "approved": True})
        return self.request("/api/v1/requests", "POST", {"request_id": "parent", "session_id": "http", "text": "阅读改成关灯。"})[1]

    def test_http_choice_is_a_plan_and_duplicate_never_becomes_grant(self):
        parent = self.seed()
        body = {"request_id": "choice", "session_id": "http", "text": "只改这一次", "clarification": {"request_id": parent["request_id"], "option_id": "once"}}
        code, task, _ = self.request("/api/v1/requests", "POST", body)
        self.assertEqual(code, 200)
        self.assertEqual(task["outcome"], "PreviewOnly")
        self.assertEqual(task["plan"][-1]["value"], "OFF")
        self.assertNotIn("decision", task)
        duplicate = self.request("/api/v1/requests", "POST", body)
        self.assertEqual(duplicate[:2], (code, task))
        self.assertEqual(self.request("/api/v1/requests", "POST", {**body, "approved": True})[0], 400)

    def test_http_identity_and_selection_fields_cannot_be_forged(self):
        parent = self.seed()
        body = {"request_id": "choice", "session_id": "http", "text": "只改这一次", "clarification": {"request_id": parent["request_id"], "option_id": "once"}}
        _, foreign, _ = self.request("/api/v1/requests", "POST", body, token="b" * 40)
        self.assertEqual(foreign["outcome"], "STALE_CLARIFICATION")
        _, injected, _ = self.request("/api/v1/requests", "POST", {**body, "clarification": {**body["clarification"], "target": "ON"}})
        self.assertEqual(injected["outcome"], "INVALID_REQUEST")


if __name__ == "__main__":
    unittest.main()
