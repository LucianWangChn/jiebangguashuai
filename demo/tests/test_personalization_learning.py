from __future__ import annotations

import copy
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from tools.personalization.app import PersonalizationApp
from tools.personalization.domain import AppError
from tools.personalization.learning import condition_state
from tools.personalization.planner import LocalPlanner
from tools.personalization.server import PersonalizationServer
from tools.personalization.store import MemoryStore
from demo.tests.test_personalization import FakeProductAgent


class LearningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "memory.sqlite"
        self.store = MemoryStore(self.path)
        self.upstream = FakeProductAgent()
        self.app = PersonalizationApp(self.store, LocalPlanner(), self.upstream)
        self.a = {"id": "user-a", "label": "A", "device_ids": ["test-light"]}
        self.b = {"id": "user-b", "label": "B", "device_ids": ["test-light"]}
        self.c = {"id": "user-c", "label": "C", "device_ids": []}
        self.app.identity_catalog = {i["id"]: i for i in (self.a, self.b, self.c)}
        self.index = 0
        self.scene = self.teach(self.a)

    def tearDown(self):
        self.temp.cleanup()

    def submit(self, text="进入阅读状态。", user=None, facts=None, session=None):
        self.index += 1
        return self.app.submit(user or self.a, {"request_id": "r" + str(self.index), "text": text,
            "session_id": session or "s" + str(self.index), "conditions": facts or {}})

    def auth(self, task, approved=True, user=None):
        return self.app.authorize(user or self.a, {"request_id": task["request_id"], "approved": approved})

    def teach(self, user):
        task = self.submit("记住，阅读时保持开灯，结束后恢复自动。", user=user)
        return self.auth(task, user=user)["memory"]

    def feedback(self, task, propose=False, reason=None, facts=None, user=None):
        return self.app.give_feedback(user or self.a, {"request_id": task["request_id"], "verdict": "reject",
            "reason": reason, "conditions": facts or {}, "propose_rule": propose})

    def rule(self):
        task = self.submit()
        fb = self.feedback(task, True, "有人休息", {"other_resting": True})
        return self.store.confirm_rule(self.a["id"], fb["rule_id"], {"expected_version": 1, "approved": True})

    def relationship(self):
        rel = self.app.propose_relationship(self.a, {"peer_id": self.b["id"], "kind": "roommate", "space_name": "共同书房",
            "device_id": "test-light", "ttl_seconds": 3600})
        return self.store.consent_relationship(self.b["id"], rel["id"], {"expected_version": 1})

    def agreement(self):
        rel = self.relationship()
        agreement = self.store.propose_agreement(self.a["id"], rel["id"], {"blocked_target": "ON", "conditions": {"other_resting": True}})
        self.store.consent_agreement(self.b["id"], agreement["id"], {"expected_version": 1})
        return rel, agreement

    def test_migration_is_repeatable_and_keeps_prior_tables(self):
        with self.store.db() as db:
            db.execute("INSERT INTO audit VALUES ('user-a','fixture','old',1)")
        MemoryStore(self.path)
        reopened = MemoryStore(self.path)
        self.assertEqual(reopened.get(self.a["id"], self.scene["id"]), self.scene)
        with reopened.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM audit WHERE record_id='old'").fetchone()[0], 1)

    def test_presentation_page_boundary_does_not_invalidate_new_plan(self):
        self.rule()
        for _ in range(99):
            self.submit(facts={'other_resting':False})
        task=self.submit(facts={'other_resting':False})
        self.assertEqual(task['status'],'PENDING_AUTHORIZATION')
        source_ids={r['source_id'] for r in task['retrieval']}
        self.assertTrue(any(r['source_type']=='episode' for r in task['retrieval']))
        result=self.auth(task)
        self.assertEqual(result['status'],'SUCCESS')
        self.assertEqual(source_ids,{r['source_id'] for r in result['retrieval']})

    def test_episode_totals_and_graph_projection_stay_owner_scoped(self):
        for _ in range(103):
            self.submit()
        learning=self.store.learning(self.a['id'])
        self.assertEqual(learning['episode_count'],103)
        self.assertEqual(learning['returned_episode_count'],100)
        self.assertEqual(len(learning['episodes']),100)
        self.assertEqual(self.store.learning(self.b['id'])['episode_count'],0)
        graph=self.app.graph(self.a)
        self.assertEqual(graph['episode_count'],103)
        self.assertEqual(graph['projected_episode_count'],103)
        self.assertEqual(len([n for n in graph['nodes'] if n['type']=='episode']),103)
        self.assertEqual(self.app.graph(self.b)['projected_episode_count'],0)

    def test_denial_without_reason_is_unknown_and_not_a_rule(self):
        task = self.submit()
        denied = self.auth(task, False)
        fb = self.feedback(task)
        self.assertIsNone(fb["reason"])
        self.assertEqual(fb["reason_status"], "UNKNOWN")
        data = self.store.learning(self.a["id"])
        self.assertEqual(data["rules"], [])
        self.assertEqual(data["episodes"][0]["authorization"], False)
        self.assertEqual(data["episodes"][0]["status"], denied["status"])
        self.assertEqual(self.submit()["status"], "PENDING_AUTHORIZATION")

    def test_feedback_is_idempotent_and_conflicts_are_rejected(self):
        task = self.submit()
        fb = self.feedback(task)
        self.assertEqual(self.feedback(task), fb)
        with self.assertRaises(AppError) as caught:
            self.feedback(task, reason="不同反馈")
        self.assertEqual(caught.exception.code, "FEEDBACK_CONFLICT")

    def test_feedback_revokes_pending_plan_without_executing(self):
        task = self.submit()
        self.feedback(task)
        self.assertEqual(self.auth(task)["status"], "DENIED")
        self.assertEqual(self.upstream.calls, [])

    def test_candidate_does_not_become_rule_until_confirmed(self):
        fb = self.feedback(self.submit(), True, "室友在休息", {"other_resting": True})
        task = self.submit(facts={"other_resting": True})
        self.assertEqual(task["status"], "PENDING_AUTHORIZATION")
        self.assertTrue(all(r["use"] == "REFERENCE_ONLY" for r in task["retrieval"]))
        self.assertEqual(self.store.learning(self.a["id"])["rules"][0]["state"], "CANDIDATE")
        self.store.confirm_rule(self.a["id"], fb["rule_id"], {"expected_version": 1, "approved": True})
        self.assertEqual(self.auth(task)["status"], "DENIED")

    def test_confirmed_rule_unknown_condition_requests_input(self):
        self.rule()
        task = self.submit()
        self.assertEqual(task["outcome"], "CONDITION_UNKNOWN")
        self.assertFalse(task["executable"])
        self.assertEqual(task["corrections"][0]["after_plan"], [])
        self.assertEqual(self.auth(task)["status"], "NEEDS_INPUT")
        self.assertEqual(self.upstream.calls, [])

    def test_explicit_false_excludes_prior_experience(self):
        self.rule()
        task = self.submit("我要看会儿书，帮我准备一下。", facts={"other_resting": False})
        self.assertEqual(task["status"], "PENDING_AUTHORIZATION")
        self.assertTrue(all(r["condition_state"] == "EXCLUDED" for r in task["retrieval"]))
        self.assertEqual(self.auth(task)["status"], "SUCCESS")

    def test_matching_rule_stops_without_silently_switching_target(self):
        self.rule()
        task = self.submit(facts={"other_resting": True})
        self.assertEqual(task["outcome"], "CONFIRMED_CONSTRAINT")
        self.assertEqual(task["plan"][-1]["value"], "ON")
        self.assertEqual(self.auth(task)["status"], "NEEDS_INPUT")
        self.assertEqual(self.upstream.calls, [])

    def test_different_target_is_not_mechanically_blocked(self):
        self.rule()
        task = self.submit("今天阅读先关灯，不要改我的习惯。", facts={"other_resting": True}, session="s1")
        self.assertEqual(task["status"], "PENDING_AUTHORIZATION")
        self.assertEqual(task["plan"][-1]["value"], "OFF")

    def test_text_does_not_silently_fill_conditions_or_infer_people(self):
        self.rule()
        task = self.submit("我要看书，室友不在。")
        self.assertEqual(task["conditions"], {})
        self.assertEqual(task["outcome"], "CONDITION_UNKNOWN")

    def test_conditions_are_strict_and_request_id_covers_them(self):
        for value in ({"other_resting": "yes"}, {"other_resting": 1}, {"admin": True}):
            with self.assertRaises(AppError):
                self.submit(facts=value)
        body = {"request_id": "bound", "text": "进入阅读状态。", "conditions": {"other_resting": True}}
        self.app.submit(self.a, body)
        with self.assertRaises(AppError) as caught:
            self.app.submit(self.a, {**body, "conditions": {"other_resting": False}})
        self.assertEqual(caught.exception.code, "REQUEST_ID_CONFLICT")

    def test_reason_and_history_do_not_cross_users(self):
        self.feedback(self.submit(), True, "私人原因", {"other_resting": True})
        self.teach(self.b)
        data = self.store.learning(self.b["id"])
        self.assertEqual(data, {"episodes": [], "rules": [], "episode_count": 0, "returned_episode_count": 0})
        self.assertEqual(self.submit(user=self.b)["retrieval"], [])

    def test_foreign_feedback_confirmation_and_delete_are_not_found(self):
        task = self.submit()
        fb = self.feedback(task, True, "说明", {"other_resting": True})
        operations = [lambda: self.feedback(task, user=self.b),
            lambda: self.store.confirm_rule(self.b["id"], fb["rule_id"], {"expected_version": 1, "approved": True}),
            lambda: self.store.delete_episode(self.b["id"], task["request_id"])]
        for operation in operations:
            with self.assertRaises(AppError) as caught:
                operation()
            self.assertEqual(caught.exception.status, 404)

    def test_deleted_episode_and_derived_rule_stay_deleted_on_old_task_access(self):
        source = self.submit()
        fb = self.feedback(source, True, "不能复活的原因", {"other_resting": True})
        self.store.confirm_rule(self.a["id"], fb["rule_id"], {"expected_version": 1, "approved": True})
        dependent = self.submit(facts={"other_resting": False})
        self.store.delete_episode(self.a["id"], source["request_id"])
        self.auth(source)
        self.store.put_task(self.a["id"], self.store.task(self.a["id"], source["request_id"]))
        data = self.store.learning(self.a["id"])
        self.assertNotIn(source["request_id"], [e["task_id"] for e in data["episodes"]])
        self.assertEqual(data["rules"], [])
        self.assertEqual(self.auth(dependent)["status"], "DENIED")
        self.assertEqual(self.store.task(self.a["id"], dependent["request_id"])["retrieval"], [])

    def test_scene_deletion_removes_experiences_rules_events_and_feedback(self):
        source = self.submit()
        self.feedback(source, True, "待删除原因", {"other_resting": True})
        self.store.delete(self.a["id"], self.scene["id"])
        self.assertEqual(self.store.learning(self.a["id"]), {"episodes": [], "rules": [], "episode_count": 0, "returned_episode_count": 0})
        task = self.store.task(self.a["id"], source["request_id"])
        self.assertEqual(task["memory"], {})
        self.assertEqual(task["retrieval"], [])
        self.assertNotIn("待删除原因", json.dumps(task, ensure_ascii=False))

    def test_episode_and_feedback_survive_reopen(self):
        source = self.submit()
        self.feedback(source, True, "明确原因", {"other_resting": True})
        before = self.store.learning(self.a["id"])
        reopened = MemoryStore(self.path)
        self.assertEqual(reopened.learning(self.a["id"]), before)

    def test_success_episode_has_each_tool_result_and_readback(self):
        task = self.auth(self.submit())
        episode = self.store.learning(self.a["id"])["episodes"][0]
        self.assertEqual(episode["status"], "SUCCESS")
        self.assertEqual(len(episode["tool_results"]), 2)
        self.assertEqual(episode["snapshot"], task["snapshot"])
        self.assertEqual(len({e["event_id"] for e in task["events"]}), len(task["events"]))
        self.assertEqual([e["sequence"] for e in task["events"]], list(range(1, len(task["events"]) + 1)))
        self.assertEqual(self.auth(task)["events"], task["events"])

    def test_preview_is_persisted_as_preview_not_device_success(self):
        app = PersonalizationApp(self.store, LocalPlanner())
        task = app.submit(self.a, {"request_id": "preview", "text": "进入阅读状态。"})
        episode = self.store.learning(self.a["id"])["episodes"][0]
        self.assertEqual(task["outcome"], "PreviewOnly")
        self.assertEqual(episode["execution_mode"], "preview")
        self.assertIsNone(episode["snapshot"])

    def test_bilateral_relationship_does_not_share_private_memories(self):
        rel = self.relationship()
        self.assertEqual(len(rel["consents"]), 2)
        self.assertEqual(self.app.memories(self.b), [])
        self.assertEqual(self.store.learning(self.b["id"])["episodes"], [])
        self.assertEqual(self.store.relationships(self.c["id"]), [])

    def test_unilateral_relationship_cannot_create_shared_rule(self):
        rel = self.app.propose_relationship(self.a, {"peer_id": self.b["id"], "kind": "roommate", "space_name": "书房", "device_id": "test-light", "ttl_seconds": 60})
        with self.assertRaises(AppError):
            self.store.propose_agreement(self.a["id"], rel["id"], {"blocked_target": "ON", "conditions": {"other_resting": True}})

    def test_unknown_peer_or_device_scope_cannot_create_relationship(self):
        for peer in ("unknown", self.c["id"]):
            with self.assertRaises(AppError):
                self.app.propose_relationship(self.a, {"peer_id": peer, "kind": "family", "space_name": "书房", "device_id": "test-light", "ttl_seconds": 60})

    def test_foreign_member_cannot_consent_or_revoke(self):
        rel = self.relationship()
        for operation in (lambda: self.store.consent_relationship(self.c["id"], rel["id"], {"expected_version": 2}), lambda: self.store.delete_relationship(self.c["id"], rel["id"])):
            with self.assertRaises(AppError) as caught:
                operation()
            self.assertEqual(caught.exception.status, 404)

    def test_shared_agreement_requires_both_consents(self):
        rel = self.relationship()
        ag = self.store.propose_agreement(self.a["id"], rel["id"], {"blocked_target": "ON", "conditions": {"other_resting": True}})
        self.assertEqual(self.submit(facts={"other_resting": True})["status"], "PENDING_AUTHORIZATION")
        self.store.consent_agreement(self.b["id"], ag["id"], {"expected_version": 1})
        task = self.submit(facts={"other_resting": True})
        self.assertEqual(task["outcome"], "CONFIRMED_CONSTRAINT")
        self.assertTrue(any(r["source_type"] == "agreement" for r in task["retrieval"]))

    def test_revocation_clears_shared_retrieval_and_invalidates_pending_plan(self):
        rel, _ = self.agreement()
        blocked = self.submit(facts={"other_resting": True})
        pending = self.submit(facts={"other_resting": False})
        self.store.delete_relationship(self.b["id"], rel["id"])
        self.assertEqual(self.store.task(self.a["id"], blocked["request_id"])["retrieval"], [])
        self.assertEqual(self.auth(pending)["status"], "DENIED")
        self.assertEqual(self.submit(facts={"other_resting": True})["status"], "PENDING_AUTHORIZATION")

    def test_expired_relationship_is_excluded_and_old_plan_invalid(self):
        self.agreement()
        task = self.submit(facts={"other_resting": False})
        with patch("tools.personalization.learning.now", return_value=10**12):
            self.assertEqual(self.auth(task)["outcome"], "STALE_POLICY")
            later = self.submit(facts={"other_resting": True})
        self.assertEqual(later["retrieval"], [])

    def test_new_agreement_invalidates_existing_pending_authorization(self):
        task = self.submit()
        self.agreement()
        self.assertEqual(self.auth(task)["status"], "DENIED")
        self.assertEqual(self.upstream.calls, [])

    def test_correction_freezes_old_plan_and_requires_fresh_authorization(self):
        old = self.submit(session="s1")
        new = self.app.correct_task(self.a, {"request_id": old["request_id"], "new_request_id": "fixed", "text": "今天阅读先关灯，不要改我的习惯。", "conditions": {}})
        self.assertEqual(self.auth(old)["status"], "DENIED")
        self.assertEqual(new["status"], "PENDING_AUTHORIZATION")
        self.assertEqual(new["plan"][-1]["value"], "OFF")
        self.assertNotIn("decision", new)
        self.assertEqual(self.upstream.calls, [])
        self.assertEqual(self.auth(new)["status"], "SUCCESS")

    def test_correction_is_idempotent_and_bound_to_original_task(self):
        old = self.submit(session="s1")
        body = {"request_id": old["request_id"], "new_request_id": "fixed", "text": "今天阅读先关灯，不要改我的习惯。", "conditions": {}}
        new = self.app.correct_task(self.a, body)
        self.assertEqual(self.app.correct_task(self.a, body), new)
        with self.assertRaises(AppError):
            self.app.correct_task(self.a, {**body, "text": "阅读结束。"})

    def test_correction_loop_and_budget_stop(self):
        old = self.submit(session="s1")
        first_body = {"request_id": old["request_id"], "new_request_id": "fixed1", "text": "今天阅读先关灯，不要改我的习惯。", "conditions": {}}
        first = self.app.correct_task(self.a, first_body)
        with self.assertRaises(AppError) as caught:
            self.app.correct_task(self.a, {**first_body, "request_id": first["request_id"], "new_request_id": "repeat"})
        self.assertEqual(caught.exception.code, "CORRECTION_BUDGET")
        second = self.app.correct_task(self.a, {**first_body, "request_id": first["request_id"], "new_request_id": "fixed2", "text": "阅读结束。"})
        with self.assertRaises(AppError):
            self.app.correct_task(self.a, {**first_body, "request_id": second["request_id"], "new_request_id": "fixed3", "text": "进入阅读状态。"})

    def test_unknown_execution_stops_without_correction_replay(self):
        task = self.submit()
        self.upstream.outcome = "UNKNOWN"
        result = self.auth(task)
        self.assertEqual(result["corrections"][0]["status"], "STOPPED_NO_REPLAY")
        with self.assertRaises(AppError):
            self.app.correct_task(self.a, {"request_id": task["request_id"], "new_request_id": "retry", "text": "进入阅读状态。", "conditions": {}})
        self.auth(task)
        self.assertEqual(len(self.upstream.calls), 1)

    def test_recovery_marks_interrupted_task_unknown_and_does_not_replay(self):
        task = self.submit()
        task["status"] = "EXECUTING"
        self.store.put_task(self.a["id"], task)
        recovered = MemoryStore(self.path)
        self.assertEqual(recovered.task(self.a["id"], task["request_id"])["status"], "UNKNOWN")
        self.assertEqual(recovered.learning(self.a["id"])["episodes"][0]["status"], "UNKNOWN")
        self.assertEqual(self.upstream.calls, [])

    def test_condition_tristate_truth_table(self):
        self.assertEqual(condition_state({"other_resting": True}, {}), "UNKNOWN")
        self.assertEqual(condition_state({"other_resting": True}, {"other_resting": None}), "UNKNOWN")
        self.assertEqual(condition_state({"other_resting": True}, {"other_resting": True}), "MATCH")
        self.assertEqual(condition_state({"other_resting": True}, {"other_resting": False}), "EXCLUDED")

    def test_new_response_shapes_conform_to_canonical_schema(self):
        from jsonschema import Draft202012Validator
        schema = json.loads((Path(__file__).resolve().parents[2] / "book/contracts/personalization.schema.json").read_text(encoding="utf-8"))
        self.rule()
        self.agreement()
        task = self.submit(facts={"other_resting": True})
        values = {"learning": self.store.learning(self.a["id"]), "memory_graph": self.app.graph(self.a)}
        for name, value in values.items():
            Draft202012Validator({**schema, "$ref": "#/$defs/" + name}).validate(value)
        for name in ("event", "retrieval", "correction"):
            for value in task[{"event": "events", "retrieval": "retrieval", "correction": "corrections"}[name]]:
                Draft202012Validator({**schema, "$ref": "#/$defs/" + name}).validate(value)
        for value in self.store.relationships(self.a["id"]):
            Draft202012Validator({**schema, "$ref": "#/$defs/relationship"}).validate(value)
        graph = self.app.graph(self.a)
        ids = {n["id"] for n in graph["nodes"]}
        self.assertTrue(all(e["source"] in ids and e["target"] in ids for e in graph["edges"]))
        self.assertFalse(any(n["type"] in ("episode", "rule") for n in self.app.graph(self.b)["nodes"]))

    def test_paired_applicability_evaluation_on_eight_unseen_requests(self):
        examples = [
            ("我要看会儿书，帮我准备一下。", {"other_resting": True}, True),
            ("准备阅读，我想安静看书。", {"other_resting": True}, True),
            ("进入阅读状态，开始新的章节。", {}, True),
            ("我要看会儿书，帮我准备一下。", {"other_resting": False}, False),
            ("准备阅读，我想安静看书。", {"other_resting": False}, False),
            ("进入阅读状态，开始新的章节。", {"other_resting": False}, False),
            ("今天阅读先关灯，不要改我的习惯。", {"other_resting": True}, False),
            ("阅读结束了。", {"other_resting": True}, False),
        ]
        before = [self.submit(text, facts=facts) for text, facts, _ in examples]
        self.rule()
        after = [self.submit(text, facts=facts) for text, facts, _ in examples]
        # Metric: a proposal marked executable despite known missing/conflicting condition.
        before_errors = sum(t.get("executable", False) for t, (_, _, blocked) in zip(before, examples) if blocked)
        after_errors = sum(t.get("executable", False) for t, (_, _, blocked) in zip(after, examples) if blocked)
        false_blocks = sum(not t.get("executable", False) for t, (_, _, blocked) in zip(after, examples) if not blocked)
        self.assertEqual((before_errors, after_errors, false_blocks), (3, 0, 0))
        self.assertEqual(self.upstream.calls, [])


class LearningHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        store = MemoryStore(Path(self.temp.name) / "http.sqlite")
        self.app = PersonalizationApp(store, LocalPlanner())
        self.users = [{"id": "user-" + c, "label": c, "token": c * 40, "device_ids": []} for c in "abc"]
        self.server = PersonalizationServer(("127.0.0.1", 0), self.app, self.users, True)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self, path, method="GET", body=None, user=0):
        req = urllib.request.Request(self.base + path, method=method, headers={"Authorization": "Bearer " + self.users[user]["token"], "Content-Type": "application/json"}, data=None if body is None else json.dumps(body).encode())
        try:
            with self.opener.open(req, timeout=4) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, json.load(exc)

    def test_full_http_feedback_candidate_confirmation_and_condition_reversal(self):
        self.request('/api/v1/requests', 'POST', {"request_id": "teach", "text": "记住，阅读时保持开灯。"})
        self.request('/api/v1/authorizations', 'POST', {"request_id": "teach", "approved": True})
        self.request('/api/v1/requests', 'POST', {"request_id": "use", "text": "进入阅读状态。"})
        status, fb = self.request('/api/v1/feedback', 'POST', {"request_id": "use", "verdict": "reject", "reason": "休息", "conditions": {"other_resting": True}, "propose_rule": True})
        self.assertEqual(status, 200)
        self.assertEqual(self.request('/api/v1/experience-rules/' + fb['rule_id'] + '/confirmation', 'POST', {"expected_version": 1, "approved": True}, user=1)[0], 404)
        self.request('/api/v1/experience-rules/' + fb['rule_id'] + '/confirmation', 'POST', {"expected_version": 1, "approved": True})
        self.assertEqual(self.request('/api/v1/requests', 'POST', {"request_id": "blocked", "text": "进入阅读状态。"})[1]['outcome'], 'CONDITION_UNKNOWN')
        self.assertEqual(self.request('/api/v1/requests', 'POST', {"request_id": "counter", "text": "进入阅读状态。", "conditions": {"other_resting": False}})[1]['outcome'], 'PreviewOnly')
        self.assertEqual(self.request('/api/v1/experiences', user=1)[1], {"episodes": [], "rules": [], "episode_count": 0, "returned_episode_count": 0})
        self.assertEqual(self.request('/api/v1/experiences/use', 'DELETE')[0], 200)
        self.assertEqual(self.request('/api/v1/experiences')[1]['rules'], [])

    def test_http_bilateral_agreement_and_foreign_revoke(self):
        status, relation = self.request('/api/v1/relationships', 'POST', {"peer_id": "user-b", "kind": "roommate", "space_name": "书房", "device_id": "", "ttl_seconds": 60})
        self.assertEqual(status, 200)
        path = '/api/v1/relationships/' + relation['id']
        self.assertEqual(self.request(path + '/confirmation', 'POST', {"expected_version": 1}, user=2)[0], 404)
        self.assertEqual(self.request(path + '/confirmation', 'POST', {"expected_version": 1}, user=1)[0], 200)
        _, agreement = self.request(path + '/agreements', 'POST', {"blocked_target": "ON", "conditions": {"other_resting": True}})
        self.assertEqual(self.request('/api/v1/agreements/' + agreement['id'] + '/confirmation', 'POST', {"expected_version": 1}, user=1)[0], 200)
        self.assertEqual(self.request(path, 'DELETE', user=2)[0], 404)
        self.assertEqual(self.request(path, 'DELETE', user=1)[0], 200)
        self.assertEqual(self.request('/api/v1/relationships')[1], {"relationships": []})


if __name__ == '__main__':
    unittest.main()
