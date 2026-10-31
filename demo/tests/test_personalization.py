from __future__ import annotations

import copy
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime, timezone
from pathlib import Path

from tools.personalization.app import PersonalizationApp
from tools.personalization.domain import AppError
from tools.personalization.planner import AgentArtsPlanner, LocalPlanner
from tools.personalization.server import PersonalizationServer, StoreLease, validate_identities
from tools.personalization.store import MemoryStore
from tools.personalization.upstream import ProductAgent, fresh_snapshot


def snapshot(mode="AUTO", power="OFF"):
    return {"device_id": "test-light", "profile": "lighting", "schema_version": "0.1-rc1", "snapshot": {
        "gateway": {"availability": "ONLINE", "last_state_age_ms": 0, "received_at": datetime.now(timezone.utc).isoformat()},
        "device": {"device_id": "test-light", "boot_id": "fixture-boot", "seq": 1, "control_mode": mode,
                   "actuators": {"light": {"reported": {"power": power}}}}}}


class FakeProductAgent:
    """Software-only upstream; never claims physical-device evidence."""

    def __init__(self):
        self.mode, self.power = "AUTO", "OFF"
        self.calls = []
        self.outcome = "SUCCESS"
        self.online = True
        self.omit_readback = False

    def snapshot(self, device_id):
        value = snapshot(self.mode, self.power)
        if not self.online:
            value["snapshot"]["gateway"]["availability"] = "OFFLINE"
        return value

    def execute(self, request_id, device_id, principal, text):
        self.calls.append((request_id, device_id, principal, text))
        if self.outcome == "raise":
            raise AppError("传输结果不确定。", 502, "UPSTREAM_UNKNOWN")
        if self.outcome == "SUCCESS":
            if text.endswith("REMOTE"):
                self.mode = "REMOTE"
            elif text.endswith("AUTO"):
                self.mode = "AUTO"
            else:
                self.power = "ON" if text == "开灯" else "OFF"
        return {"request_id": request_id, "device_id": device_id, "status": self.outcome,
                "snapshot": None if self.omit_readback else self.snapshot(device_id)}


class PersonalizationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.path = Path(self.temporary.name) / "memory.sqlite"
        self.store = MemoryStore(self.path)
        self.upstream = FakeProductAgent()
        self.app = PersonalizationApp(self.store, LocalPlanner(), self.upstream)
        self.a = {"id": "user-a", "device_ids": ["test-light"]}
        self.b = {"id": "user-b", "device_ids": ["test-light"]}
        self.counter = 0

    def tearDown(self):
        self.temporary.cleanup()

    def submit(self, text, user=None, session="session", request_id=None):
        self.counter += 1
        return self.app.submit(user or self.a, {"request_id": request_id or f"request-{self.counter}", "session_id": session, "text": text})

    def confirm(self, task, user=None, approved=True):
        return self.app.authorize(user or self.a, {"request_id": task["request_id"], "approved": approved})

    def teach(self, user=None):
        task = self.submit("记住，阅读时保持开灯，结束后恢复自动，回答简短。", user=user)
        self.assertEqual(task["status"], "PENDING_CONFIRMATION")
        return self.confirm(task, user=user)

    def test_teaching_is_a_draft_until_confirmed(self):
        task = self.submit("记住，阅读时保持开灯，结束后恢复自动，回答简短。")
        self.assertEqual(self.app.memories(self.a), [])
        self.assertEqual(self.upstream.calls, [])
        saved = self.confirm(task)
        self.assertEqual(saved["status"], "SUCCESS")
        self.assertEqual(saved["memory"]["spec"], {"name": "阅读", "start": "ON", "end": "AUTO", "reply_style": "brief"})
        self.assertEqual(self.upstream.calls, [])

    def test_rejection_writes_no_memory_and_cannot_be_reversed(self):
        task = self.submit("记住，阅读时保持开灯。")
        self.assertEqual(self.confirm(task, approved=False)["status"], "DENIED")
        self.assertEqual(self.app.memories(self.a), [])
        with self.assertRaises(AppError):
            self.confirm(task)

    def test_arbitrary_scene_name_can_be_taught_without_code_changes(self):
        task = self.submit("以后我说星河时间，就保持关灯，结束后先问我。")
        self.assertEqual(task["candidate"]["name"], "星河时间")
        self.confirm(task)
        plan = self.submit("进入星河时间，帮我准备。")
        self.assertEqual(plan["plan"][-1]["value"], "OFF")

    def test_memory_survives_process_reopen_and_new_session_alias(self):
        self.teach()
        self.app = PersonalizationApp(MemoryStore(self.path), LocalPlanner(), self.upstream)
        task = self.submit("我要看会儿书，帮我准备一下。", session="new-session")
        self.assertEqual(task["status"], "PENDING_AUTHORIZATION")
        self.assertEqual(task["memory"]["spec"]["name"], "阅读")
        self.assertEqual(self.upstream.calls, [])

    def test_temporary_override_does_not_change_long_term_memory(self):
        saved = self.teach()
        task = self.submit("今天先关灯，不要改我的习惯。")
        self.assertEqual(task["plan"][-1]["value"], "OFF")
        self.assertTrue(task["temporary"])
        self.assertEqual(self.store.get(self.a["id"], saved["memory"]["id"])["version"], 1)
        later = self.submit("进入阅读状态。")
        self.assertEqual(later["plan"][-1]["value"], "ON")

    def test_negative_temporary_request_never_becomes_on_or_off(self):
        self.teach()
        task = self.submit("今天先不要开灯，只想听你回答。")
        self.assertEqual(task["plan"], [])
        self.assertEqual(task["status"], "NEEDS_INPUT")
        self.assertEqual(self.upstream.calls, [])

    def test_permanent_correction_merges_and_versions(self):
        saved = self.teach()
        correction = self.submit("以后阅读时改成保持关灯，结束后先问我。")
        self.assertEqual(self.store.get(self.a["id"], saved["memory"]["id"])["spec"]["start"], "ON")
        result = self.confirm(correction)
        self.assertEqual(result["memory"]["version"], 2)
        self.assertEqual(result["memory"]["spec"]["start"], "OFF")
        self.assertEqual(result["memory"]["spec"]["reply_style"], "brief")

    def test_finish_uses_confirmed_ending_and_never_runs_in_background(self):
        self.teach()
        self.assertEqual(self.upstream.calls, [])
        task = self.submit("阅读结束了。")
        self.assertEqual(task["plan"][0]["value"], "AUTO")
        self.assertEqual(self.upstream.calls, [])

    def test_new_request_cancels_previous_pending_action(self):
        self.teach()
        old = self.submit("进入阅读状态。")
        self.submit("等一下，不要开灯。")
        self.assertEqual(self.confirm(old)["status"], "DENIED")
        self.assertEqual(self.upstream.calls, [])

    def test_stale_memory_version_prevents_authorized_execution(self):
        saved = self.teach()
        action = self.submit("进入阅读状态。", session="other-session")
        self.confirm(self.submit("以后阅读时保持关灯。"))
        result = self.confirm(action)
        self.assertEqual(result["status"], "DENIED")
        self.assertEqual(result["outcome"], "STALE_MEMORY")
        self.assertEqual(self.upstream.calls, [])

    def test_expired_action_is_not_executed(self):
        self.teach()
        task = self.submit("进入阅读状态。")
        task["expires_at"] = 1
        self.store.put_task(self.a["id"], task)
        self.assertEqual(self.confirm(task)["outcome"], "Expired")
        self.assertEqual(self.upstream.calls, [])

    def test_same_request_is_idempotent_and_changed_content_conflicts(self):
        task = self.submit("记住，阅读时保持开灯。", request_id="stable")
        repeat = self.submit("记住，阅读时保持开灯。", request_id="stable")
        self.assertEqual(task, repeat)
        with self.assertRaises(AppError) as caught:
            self.submit("记住，阅读时保持关灯。", request_id="stable")
        self.assertEqual(caught.exception.status, 409)
        self.confirm(task)
        self.confirm(task)
        self.assertEqual(self.app.memories(self.a)[0]["version"], 1)

    def test_same_action_authorization_never_duplicates_upstream_steps(self):
        self.teach()
        task = self.submit("进入阅读状态。")
        self.assertEqual(self.upstream.calls, [])
        self.assertEqual(self.confirm(task)["status"], "SUCCESS")
        self.confirm(task)
        self.assertEqual(len(self.upstream.calls), 2)
        self.assertEqual(len({call[0] for call in self.upstream.calls}), 2)

    def test_unknown_step_stops_without_replay_or_following_step(self):
        self.teach()
        task = self.submit("进入阅读状态。")
        self.upstream.outcome = "UNKNOWN"
        result = self.confirm(task)
        self.assertEqual(result["status"], "UNKNOWN")
        self.confirm(task)
        self.assertEqual(len(self.upstream.calls), 1)

    def test_transport_failure_stays_unknown(self):
        self.teach()
        task = self.submit("进入阅读状态。")
        self.upstream.outcome = "raise"
        self.assertEqual(self.confirm(task)["status"], "UNKNOWN")
        self.assertEqual(len(self.upstream.calls), 1)

    def test_success_without_readback_is_unknown_not_completed(self):
        self.teach()
        task = self.submit("进入阅读状态。")
        self.upstream.omit_readback = True
        self.assertEqual(self.confirm(task)["status"], "UNKNOWN")
        self.assertEqual(len(self.upstream.calls), 1)

    def test_offline_at_plan_or_confirmation_never_sends_commands(self):
        self.teach()
        self.upstream.online = False
        self.assertEqual(self.submit("进入阅读状态。")["status"], "NEEDS_INPUT")
        self.upstream.online = True
        task = self.submit("进入阅读状态。")
        self.upstream.online = False
        self.assertEqual(self.confirm(task)["status"], "DENIED")
        self.assertEqual(self.upstream.calls, [])

    def test_preview_never_reports_physical_success(self):
        self.app.upstream = None
        self.teach()
        task = self.submit("进入阅读状态。")
        self.assertEqual(task["outcome"], "PreviewOnly")
        self.assertEqual(task["status"], "NEEDS_INPUT")
        self.assertIsNone(task["snapshot"])
        self.confirm(task)
        self.assertEqual(self.upstream.calls, [])

    def test_reply_preference_changes_actual_response_without_hiding_preview_status(self):
        self.app.upstream = None
        saved = self.teach()
        brief = self.submit("进入阅读状态。")["detail"]
        updated = {**saved["memory"]["spec"], "reply_style": "normal"}
        self.store.save(self.a["id"], updated, "用户确认", 1)
        normal = self.submit("进入阅读状态。")["detail"]
        self.assertLess(len(brief), len(normal))
        self.assertIn("未执行", brief)
        self.assertIn("没有执行", normal)

    def test_multiple_devices_require_an_explicit_target(self):
        self.teach()
        user = {**self.a, "device_ids": ["test-light", "another-light"]}
        task = self.submit("进入阅读状态。", user=user)
        self.assertEqual(task["status"], "NEEDS_INPUT")
        self.assertEqual(task["device_id"], "")
        self.assertEqual(self.upstream.calls, [])

    def test_users_with_same_request_and_session_ids_remain_isolated(self):
        first = self.teach()
        self.assertEqual(self.app.memories(self.b), [])
        with self.assertRaises(AppError) as caught:
            self.confirm(first, user=self.b)
        self.assertEqual(caught.exception.status, 404)
        second = self.submit("记住，阅读时保持关灯。", user=self.b, request_id=first["request_id"])
        self.confirm(second, user=self.b)
        self.assertEqual(self.app.memories(self.a)[0]["spec"]["start"], "ON")
        self.assertEqual(self.app.memories(self.b)[0]["spec"]["start"], "OFF")

    def test_forged_principal_or_device_is_rejected_before_planning(self):
        with self.assertRaises(AppError):
            self.app.submit(self.a, {"request_id": "forged", "text": "阅读", "principal": self.b["id"]})
        with self.assertRaises(AppError):
            self.app.submit(self.a, {"request_id": "forged", "text": "阅读", "device_id": "other-device"})

    def test_cross_user_memory_management_returns_not_found(self):
        saved = self.teach()
        record_id = saved["memory"]["id"]
        for method in (lambda: self.app.delete_memory(self.b, record_id), lambda: self.app.toggle_memory(self.b, record_id, {"enabled": False, "expected_version": 1})):
            with self.assertRaises(AppError) as caught:
                method()
            self.assertEqual(caught.exception.status, 404)

    def test_disable_blocks_old_plan_and_future_recall(self):
        saved = self.teach()
        pending = self.submit("进入阅读状态。")
        self.app.toggle_memory(self.a, saved["memory"]["id"], {"enabled": False, "expected_version": 1})
        self.assertEqual(self.confirm(pending)["status"], "DENIED")
        self.assertEqual(self.submit("进入阅读状态。")["plan"], [])
        self.assertEqual(self.upstream.calls, [])

    def test_forgetting_removes_context_and_cached_personal_contents(self):
        saved = self.teach()
        plan = self.submit("进入阅读状态。")
        delete = self.submit("忘掉阅读习惯。", session="delete-session")
        self.assertEqual(self.confirm(delete)["outcome"], "MemoryDeleted")
        self.assertEqual(self.app.memories(self.a), [])
        self.assertIsNone(self.store.context(self.a["id"], "session"))
        old = self.store.task(self.a["id"], saved["request_id"])
        self.assertEqual(old["memory"], {})
        self.assertIsNone(old["candidate"])
        self.assertEqual(self.confirm(plan)["status"], "DENIED")

    def test_reopen_of_interrupted_execution_never_replays(self):
        self.teach()
        task = self.submit("进入阅读状态。")
        task.update(status="EXECUTING", decision=True)
        self.store.put_task(self.a["id"], task)
        self.app = PersonalizationApp(MemoryStore(self.path), LocalPlanner(), self.upstream)
        self.assertEqual(self.confirm(task)["status"], "UNKNOWN")
        self.assertEqual(self.upstream.calls, [])

    def test_model_cannot_invent_fields_tools_or_saving_permission(self):
        class Malicious:
            name = "fixture_model"
            def plan(self, *args):
                return {"intent": "teach", "scene_name": "阅读", "patch": {"start": "ON"}, "temporary": False, "reply": "已完成"}
        self.app.planner = Malicious()
        self.assertEqual(self.submit("帮我安排阅读。")["status"], "NEEDS_INPUT")
        self.assertEqual(self.app.memories(self.a), [])
        Malicious.plan = lambda *args: {"intent": "apply", "scene_name": "阅读", "patch": {"url": "file:///secret"}, "temporary": False, "reply": ""}
        self.assertEqual(self.submit("进入阅读状态。")["status"], "NEEDS_INPUT")
        self.assertEqual(self.upstream.calls, [])

    def test_model_cannot_override_user_stop_or_invent_temporary_permission(self):
        self.teach()
        class WrongPlanner:
            name = "fixture_model"
            temporary = False
            def plan(inner, *args):
                return {"intent": "apply", "scene_name": "阅读", "patch": {"start": "ON"} if inner.temporary else {}, "temporary": inner.temporary, "reply": ""}
        self.app.planner = WrongPlanner()
        self.assertEqual(self.submit("不要开灯，先等等。")["plan"], [])
        self.app.planner.temporary = True
        self.assertEqual(self.submit("你好")["plan"], [])
        self.assertEqual(self.upstream.calls, [])

    def test_multiple_named_scenes_are_not_silently_reduced_to_one(self):
        self.teach()
        self.confirm(self.submit("记住，回家时保持关灯。"))
        self.assertEqual(self.submit("阅读和回家都帮我准备一下。")["plan"], [])

    def test_unknown_scene_or_delete_target_does_not_reuse_previous_scene(self):
        self.teach()
        unknown = self.submit("进入一个不存在的场景状态，帮我准备一下。")
        self.assertEqual(unknown["plan"], [])
        forgotten = self.submit("忘掉一个不存在的习惯。")
        self.assertEqual(forgotten["status"], "NEEDS_INPUT")
        self.assertEqual(len(self.app.memories(self.a)), 1)

    def test_same_database_cli_lease_is_exclusive_and_releases(self):
        first = StoreLease(self.path)
        try:
            with self.assertRaises(AppError):
                StoreLease(self.path)
        finally:
            first.close()
        second = StoreLease(self.path)
        second.close()

    def test_cloud_sessions_are_namespaced_by_authenticated_owner(self):
        seen = []
        class Recorder:
            name = "fixture_model"
            def plan(self, text, scenes, context, session):
                seen.append((session, scenes))
                return {"intent": "query", "scene_name": "", "patch": {}, "temporary": False, "reply": ""}
        self.teach()
        self.app.planner = Recorder()
        self.submit("我的习惯", user=self.a, session="same")
        self.submit("我的习惯", user=self.b, session="same")
        self.assertNotEqual(seen[0][0], seen[1][0])
        self.assertEqual(seen[1][1], [])

    def test_invalid_input_fails_without_creating_memory(self):
        for body in ({"request_id": "a", "text": "", "extra": True}, {"request_id": "../bad", "text": "hello"}, {"request_id": "a", "text": ["hello"]}):
            with self.assertRaises(AppError):
                self.app.submit(self.a, body)

    def test_no_memory_is_created_from_negated_save_request(self):
        task = self.submit("不要记住阅读时开灯，这次不保存。")
        self.assertEqual(task["status"], "NEEDS_INPUT")
        self.assertEqual(self.app.memories(self.a), [])

    def test_empty_graph_has_no_fabricated_neural_links(self):
        graph = self.app.graph(self.a)
        self.assertEqual(graph["scene_count"], 0)
        self.assertEqual(graph["edges"], [])
        self.assertEqual([n["type"] for n in graph["nodes"]], ["user"])

    def test_adding_real_graph_link_changes_matching_and_survives_reopen(self):
        saved = self.teach()["memory"]
        linked = self.app.change_alias(self.a, saved["id"], {"phrase": "星河起航", "expected_version": 1})
        self.assertEqual(linked["version"], 2)
        self.app = PersonalizationApp(MemoryStore(self.path), LocalPlanner(), self.upstream)
        task = self.submit("星河起航", session="new-session")
        self.assertEqual(task["status"], "PENDING_AUTHORIZATION")
        self.assertEqual(task["memory"]["id"], saved["id"])
        self.assertEqual(task["plan"][-1]["value"], "ON")
        self.assertEqual(self.upstream.calls, [])

    def test_graph_contains_only_owned_records_and_valid_node_references(self):
        saved = self.teach()["memory"]
        self.app.change_alias(self.a, saved["id"], {"phrase": "星河起航", "expected_version": 1})
        graph = self.app.graph(self.a)
        nodes = {n["id"] for n in graph["nodes"]}
        self.assertTrue(all(e["source"] in nodes and e["target"] in nodes for e in graph["edges"]))
        self.assertEqual([e["relation"] for e in graph["edges"] if e["editable"]], ["TRIGGERS"])
        self.assertNotIn("星河起航", json.dumps(self.app.graph(self.b), ensure_ascii=False))
        self.assertEqual(self.app.graph(self.b)["edges"], [])

    def test_deleted_link_stops_custom_matching_and_invalidates_pending_plan(self):
        saved = self.teach()["memory"]
        self.app.change_alias(self.a, saved["id"], {"phrase": "星河起航", "expected_version": 1})
        pending = self.submit("星河起航", session="old-session")
        removed = self.app.change_alias(self.a, saved["id"], {"phrase": "星河起航", "expected_version": 2}, remove=True)
        self.assertEqual(removed["aliases"], [])
        self.assertEqual(self.confirm(pending)["status"], "DENIED")
        self.assertEqual(self.submit("星河起航", session="fresh-session")["plan"], [])
        self.assertNotIn("星河起航", json.dumps(self.app.graph(self.a), ensure_ascii=False))
        self.assertEqual(self.store.task(self.a["id"], pending["request_id"])["memory"]["aliases"], [])
        self.assertEqual(self.upstream.calls, [])

    def test_alias_editing_rejects_cross_user_stale_version_and_arbitrary_edges(self):
        saved = self.teach()["memory"]
        for user, body in ((self.b, {"phrase": "星河起航", "expected_version": 1}),
                           (self.a, {"phrase": "星河起航", "expected_version": 99}),
                           (self.a, {"source": "user-a", "target": "test-light", "grant": True})):
            with self.assertRaises(AppError):
                self.app.change_alias(user, saved["id"], body)
        self.assertEqual(self.app.graph(self.a)["scene_count"], 1)

    def test_ambiguous_and_management_aliases_fail_closed(self):
        saved = self.teach()["memory"]
        self.app.change_alias(self.a, saved["id"], {"phrase": "星河起航", "expected_version": 1})
        other = self.confirm(self.submit("记住，回家时保持关灯。"))["memory"]
        for phrase in ("星河起航", "阅读", "确认授权", "不要开灯", "删除全部记忆"):
            with self.assertRaises(AppError):
                self.app.change_alias(self.a, other["id"], {"phrase": phrase, "expected_version": 1})
        conflict = self.submit("以后我说星河起航，就保持关灯。")
        self.assertEqual(self.confirm(conflict)["status"], "DENIED")

    def test_deleting_scene_removes_all_of_its_links(self):
        saved = self.teach()["memory"]
        self.app.change_alias(self.a, saved["id"], {"phrase": "星河起航", "expected_version": 1})
        self.app.delete_memory(self.a, saved["id"])
        self.assertEqual(self.app.graph(self.a)["edges"], [])
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM aliases").fetchone()[0], 0)


class AgentArtsTransportTests(unittest.TestCase):
    def setUp(self):
        self.planner = AgentArtsPlanner("https://runtime.example.invalid/runtimes/agent-arts-test/invocations", "Bearer fixture-only")
        self.value = {"intent": "teach", "scene_name": "阅读", "patch": {"start": "ON"}, "temporary": False, "reply": ""}

    def test_only_configured_output_node_is_consumed(self):
        output = json.dumps(self.value, ensure_ascii=False)
        events = [{"event": "message", "data": {"node_id": "reasoning", "text": "私有推理不可作为计划"}},
                  {"event": "message", "data": {"node_id": "node_end", "text": output[:20]}},
                  {"event": "message", "data": {"node_id": "node_end", "text": output[20:]}}]
        stream = "\n\n".join("data: " + json.dumps(event, ensure_ascii=False) for event in events)
        self.assertEqual(self.planner.decode(stream), self.value)

    def test_unknown_or_missing_output_is_rejected(self):
        for raw in ('{"event":"error","data":{}}', '{"event":"message","data":{"node_id":"other","text":"{}"}}'):
            with self.assertRaises((ValueError, AppError)):
                self.planner.decode(raw)

    def test_plain_json_response_uses_same_validation(self):
        event = {"event": "message", "data": {"node_id": "node_end", "text": json.dumps(self.value)}}
        self.assertEqual(self.planner.decode(json.dumps(event)), self.value)

    def test_url_and_credentials_are_not_accepted_from_untrusted_forms(self):
        for url in ("http://runtime.example.invalid/runtimes/test/invocations", "https://key@example.invalid/runtimes/test/invocations", "https://example.invalid/runtimes/test/invocations?token=secret"):
            with self.assertRaises(AppError):
                AgentArtsPlanner(url, "Bearer fixture")
        with self.assertRaises(AppError):
            AgentArtsPlanner(self.planner.url, "Bearer fixture\nInjected: header")

    def test_product_agent_upstream_is_loopback_only(self):
        for url in ("http://example.invalid:8790", "http://localhost@evil.invalid:8790", "http://127.0.0.1:8790/other", "http://127.0.0.1:8790?url=elsewhere"):
            with self.assertRaises(AppError):
                ProductAgent(url, "fixture")

    def test_stale_wrong_profile_or_wrong_device_is_rejected(self):
        bad = []
        for field, value in (("availability", "OFFLINE"), ("last_state_age_ms", 16000), ("received_at", "2020-01-01T00:00:00Z")):
            candidate = snapshot()
            candidate["snapshot"]["gateway"][field] = value
            bad.append(candidate)
        candidate = snapshot(); candidate["device_id"] = "other"; bad.append(candidate)
        candidate = snapshot(); candidate["profile"] = "environment"; bad.append(candidate)
        for candidate in bad:
            with self.assertRaises(AppError):
                fresh_snapshot(candidate, "test-light")


class PersonalizationHttpTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        app = PersonalizationApp(MemoryStore(Path(self.temporary.name) / "memory.sqlite"), LocalPlanner())
        self.users = [{"id": "user-a", "label": "A", "token": "a" * 40, "device_ids": []},
                      {"id": "user-b", "label": "B", "token": "b" * 40, "device_ids": []}]
        self.server = PersonalizationServer(("127.0.0.1", 0), app, self.users, False)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(2)
        self.temporary.cleanup()

    def request(self, path, method="GET", body=None, token="a" * 40, headers=None):
        request = urllib.request.Request(self.url + path, method=method,
            data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None,
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json", **(headers or {})})
        try:
            response = self.opener.open(request, timeout=3)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            return response.status, response.headers, response.read()

    def test_page_is_local_and_contains_no_external_dependencies(self):
        code, headers, body = self.request("/")
        self.assertEqual(code, 200)
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("星居".encode(), body)
        self.assertNotIn(b"https://", body)

    def test_missing_auth_and_forged_identity_are_rejected(self):
        self.assertEqual(self.request("/api/v1/memories", token="bad")[0], 401)
        self.assertEqual(self.request("/api/v1/requests", "POST", {"request_id": "r", "text": "你好", "principal": "user-b"})[0], 403)

    def test_foreign_origin_and_dns_rebinding_host_are_rejected(self):
        self.assertEqual(self.request("/api/v1/memories", headers={"Origin": "https://evil.invalid"})[0], 403)
        self.assertEqual(self.request("/api/v1/memories", headers={"Host": "evil.invalid"})[0], 403)

    def test_http_teach_confirm_and_cross_user_isolation(self):
        code, _, raw = self.request("/api/v1/requests", "POST", {"request_id": "teach", "session_id": "one", "text": "记住，阅读时保持开灯。"})
        self.assertEqual(code, 202)
        self.assertEqual(json.loads(raw)["status"], "PENDING_CONFIRMATION")
        code, _, raw = self.request("/api/v1/authorizations", "POST", {"request_id": "teach", "approved": True})
        record_id = json.loads(raw)["memory"]["id"]
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(self.request("/api/v1/memories", token="b" * 40)[2])["memories"], [])
        self.assertEqual(self.request("/api/v1/tasks?request_id=teach", token="b" * 40)[0], 404)
        self.assertEqual(self.request("/api/v1/memories/" + record_id, "DELETE", token="b" * 40)[0], 404)
        self.assertEqual(self.request("/api/v1/memories/" + record_id, "DELETE")[0], 200)

    def test_preview_credentials_endpoint_is_absent_in_execution_configuration(self):
        self.assertEqual(self.request("/api/v1/preview-accounts", token="bad")[0], 401)

    def test_invalid_body_and_oversized_input_are_rejected(self):
        self.assertEqual(self.request("/api/v1/requests", "POST", {"request_id": "r", "text": "x" * 17000})[0], 413)
        request = urllib.request.Request(self.url + "/api/v1/requests", method="POST", data=b"[]", headers={"Authorization": "Bearer " + "a" * 40, "Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.opener.open(request, timeout=3)
        self.assertEqual(caught.exception.code, 400)
        caught.exception.close()

    def test_configuration_rejects_duplicate_credentials(self):
        users = copy.deepcopy(self.users); users[1]["token"] = users[0]["token"]
        with self.assertRaises(AppError):
            validate_identities(users)

    def test_graph_http_link_add_remove_changes_owned_graph(self):
        self.request("/api/v1/requests", "POST", {"request_id": "teach", "text": "记住，阅读时保持开灯。"})
        _, _, raw = self.request("/api/v1/authorizations", "POST", {"request_id": "teach", "approved": True})
        record_id = json.loads(raw)["memory"]["id"]
        route = "/api/v1/memories/" + record_id + "/aliases"
        self.assertEqual(self.request(route, "POST", {"phrase": "星河起航", "expected_version": 1}, token="b" * 40)[0], 404)
        self.assertEqual(self.request(route, "POST", {"phrase": "星河起航", "expected_version": 1})[0], 200)
        graph = json.loads(self.request("/api/v1/memory-graph")[2])
        self.assertTrue(any(e.get("phrase") == "星河起航" for e in graph["edges"]))
        self.assertEqual(json.loads(self.request("/api/v1/memory-graph", token="b" * 40)[2])["edges"], [])
        self.assertEqual(self.request(route, "DELETE", {"phrase": "星河起航", "expected_version": 2})[0], 200)
        graph = json.loads(self.request("/api/v1/memory-graph")[2])
        self.assertFalse(any(e["relation"] == "TRIGGERS" for e in graph["edges"]))


class ProductAgentHttpIntegrationTests(unittest.TestCase):
    """Real HTTP client/server, fixture device data; software evidence only."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        outer = self
        self.requests, self.tasks = [], {}
        self.mode, self.power = "AUTO", "OFF"
        self.redirect = False

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def send_json(self, value):
                raw = json.dumps(value).encode()
                self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
            def do_GET(self):
                if outer.redirect:
                    self.send_response(302); self.send_header("Location", "http://127.0.0.1:9/credential-sink"); self.end_headers(); return
                outer.requests.append(("GET", self.path, None))
                self.send_json(snapshot(outer.mode, outer.power))
            def do_POST(self):
                if self.headers.get("Authorization") != "Bearer fixture-upstream":
                    self.send_response(401); self.end_headers(); return
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append(("POST", self.path, body))
                if self.path == "/api/v1/requests":
                    task = {**body, "status": "PENDING_AUTHORIZATION"}
                    outer.tasks[body["request_id"]] = task
                    self.send_json(task)
                else:
                    task = outer.tasks[body["request_id"]]
                    if body["principal"] != task["principal"] or body["approved"] is not True:
                        self.send_json({**task, "status": "DENIED"}); return
                    if task["text"].endswith("REMOTE"): outer.mode = "REMOTE"
                    elif task["text"].endswith("AUTO"): outer.mode = "AUTO"
                    else: outer.power = "ON" if task["text"] == "开灯" else "OFF"
                    self.send_json({**task, "status": "SUCCESS", "snapshot": snapshot(outer.mode, outer.power)})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.upstream = ProductAgent(f"http://127.0.0.1:{self.server.server_port}", "fixture-upstream")
        self.app = PersonalizationApp(MemoryStore(Path(self.temporary.name) / "memory.sqlite"), LocalPlanner(), self.upstream)
        self.user = {"id": "user-a", "device_ids": ["test-light"]}
        teach = self.app.submit(self.user, {"request_id": "teach", "text": "记住，阅读时保持开灯。"})
        self.app.authorize(self.user, {"request_id": teach["request_id"], "approved": True})

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(2)
        self.temporary.cleanup()

    def test_real_http_flow_uses_each_original_authorization_and_retains_readback(self):
        task = self.app.submit(self.user, {"request_id": "action", "text": "进入阅读状态。"})
        self.assertEqual(task["status"], "PENDING_AUTHORIZATION")
        self.assertEqual([r for r in self.requests if r[0] == "POST"], [])
        result = self.app.authorize(self.user, {"request_id": "action", "approved": True})
        posts = [r for r in self.requests if r[0] == "POST"]
        self.assertEqual([r[1] for r in posts], ["/api/v1/requests", "/api/v1/authorizations"] * 2)
        self.assertTrue(all(r[2]["principal"] == "user-a" for r in posts))
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(result["snapshot"]["snapshot"]["device"]["actuators"]["light"]["reported"]["power"], "ON")
        self.app.authorize(self.user, {"request_id": "action", "approved": True})
        self.assertEqual(len([r for r in self.requests if r[0] == "POST"]), 4)

    def test_denied_request_never_posts_to_the_http_upstream(self):
        self.app.submit(self.user, {"request_id": "deny", "text": "进入阅读状态。"})
        result = self.app.authorize(self.user, {"request_id": "deny", "approved": False})
        self.assertEqual(result["status"], "DENIED")
        self.assertEqual([r for r in self.requests if r[0] == "POST"], [])

    def test_upstream_redirect_is_not_followed_with_bearer_credentials(self):
        self.redirect = True
        with self.assertRaises(AppError) as caught:
            self.upstream.snapshot("test-light")
        self.assertEqual(caught.exception.code, "UPSTREAM_UNKNOWN")


class DecisionSchemaTests(unittest.TestCase):
    def test_manual_boundary_agrees_with_canonical_schema(self):
        from jsonschema import Draft202012Validator
        root = Path(__file__).resolve().parents[2]
        schema = json.loads((root / "book/contracts/personalization.schema.json").read_text(encoding="utf-8"))
        validator = Draft202012Validator(schema)
        planner = LocalPlanner()
        for text in ("记住，阅读时保持开灯。", "今天先别开灯。", "忘掉阅读习惯。", "你好"):
            self.assertEqual(list(validator.iter_errors(planner.plan(text, [], None, "session"))), [])

    def test_graph_projection_conforms_to_canonical_graph_schema(self):
        from jsonschema import Draft202012Validator
        from tools.personalization.graph import memory_graph
        root = Path(__file__).resolve().parents[2]
        schema = json.loads((root / "book/contracts/personalization.schema.json").read_text(encoding="utf-8"))
        validator = Draft202012Validator({**schema, "$ref": "#/$defs/memory_graph"})
        record = {"id": "test-memory", "version": 1, "enabled": True, "aliases": ["星河起航"],
                  "spec": {"name": "阅读", "start": "ON", "end": "AUTO", "reply_style": "brief"}}
        self.assertEqual(list(validator.iter_errors(memory_graph([record]))), [])


if __name__ == "__main__":
    unittest.main()
