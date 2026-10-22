from __future__ import annotations

import concurrent.futures
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

from iot_gateway.service_records import (
    MAX_SNAPSHOT_BYTES,
    ServiceRecordConflict,
    ServiceRecordError,
    ServiceRecordNotFound,
    ServiceRecordStore,
)


def _body(version: int = 0, **overrides: object) -> dict:
    result = {
        "service_id": "tasks:owner-1", "principal": "owner-1",
        "expected_version": version,
        "snapshot": {"tasks": [{"task_id": "task-1", "status": "PENDING_AUTHORIZATION"}]},
        "events": [{"event_id": f"event-{version + 1}", "source": "tablet"}],
        "actions": [{"action_id": f"action-{version + 1}", "opaque": {"type": "receipt"}}],
    }
    result.update(overrides)
    return result


class ServiceRecordStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "service-tasks.sqlite3"
        self.store = ServiceRecordStore(self.path)

    def counts(self) -> tuple[int, int]:
        with closing(sqlite3.connect(self.path)) as connection:
            return (
                connection.execute("SELECT COUNT(*) FROM service_events").fetchone()[0],
                connection.execute("SELECT COUNT(*) FROM service_actions").fetchone()[0],
            )

    def test_snapshot_and_receipts_survive_store_restart(self) -> None:
        expected = self.store.commit(_body())
        restarted = ServiceRecordStore(self.path)
        self.assertEqual(restarted.get("tasks:owner-1", "owner-1"), expected)
        self.assertEqual(self.counts(), (1, 1))
        self.assertEqual(expected["version"], 1)

    def test_cas_rejects_stale_and_missing_versions_without_modification(self) -> None:
        with self.assertRaises(ServiceRecordConflict):
            self.store.commit(_body(3))
        current = self.store.commit(_body())
        with self.assertRaises(ServiceRecordConflict):
            self.store.commit(_body())
        self.assertEqual(self.store.get("tasks:owner-1", "owner-1"), current)
        self.assertEqual(self.counts(), (1, 1))

    def test_same_action_on_another_device_is_not_written_twice(self) -> None:
        original = self.store.commit(_body())
        replay = _body(1, snapshot={"status": "SHOULD_NOT_COMMIT"},
                       actions=[{"action_id": "action-1", "source": "watch"}])
        with self.assertRaises(ServiceRecordConflict):
            self.store.commit(replay)
        self.assertEqual(self.store.get("tasks:owner-1", "owner-1"), original)
        self.assertEqual(self.counts(), (1, 1))

    def test_duplicate_event_rolls_back_new_snapshot_and_action(self) -> None:
        original = self.store.commit(_body())
        with self.assertRaises(ServiceRecordConflict):
            self.store.commit(_body(1, events=[{"event_id": "event-1"}]))
        self.assertEqual(self.store.get("tasks:owner-1", "owner-1"), original)
        self.assertEqual(self.counts(), (1, 1))

    def test_principal_cannot_read_or_take_over_existing_service(self) -> None:
        original = self.store.commit(_body())
        with self.assertRaises(ServiceRecordNotFound):
            self.store.get("tasks:owner-1", "owner-2")
        for expected in (0, 1):
            with self.subTest(expected=expected):
                with self.assertRaises(ServiceRecordNotFound):
                    self.store.commit(_body(expected, principal="owner-2"))
        self.assertEqual(self.store.get("tasks:owner-1", "owner-1"), original)

    def test_receipt_ids_are_scoped_to_service(self) -> None:
        self.store.commit(_body())
        self.store.commit(_body(service_id="tasks:owner-2", principal="owner-2"))
        self.assertEqual(self.counts(), (2, 2))

    def test_two_store_instances_race_one_cas_wins(self) -> None:
        self.store.commit(_body())
        barrier = threading.Barrier(2)

        def update(index: int) -> str:
            other = ServiceRecordStore(self.path)
            barrier.wait(timeout=3)
            try:
                other.commit(_body(1, snapshot={"winner": index},
                                   events=[{"event_id": f"race-event-{index}"}],
                                   actions=[{"action_id": f"race-action-{index}"}]))
                return "committed"
            except ServiceRecordConflict:
                return "conflict"

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(update, (1, 2)))
        self.assertCountEqual(results, ["committed", "conflict"])
        self.assertEqual(self.store.get("tasks:owner-1", "owner-1")["version"], 2)
        self.assertEqual(self.counts(), (2, 2))

    def test_failure_after_snapshot_and_event_write_rolls_back_whole_transaction(self) -> None:
        original = self.store.commit(_body())
        with closing(sqlite3.connect(self.path)) as connection:
            connection.executescript("""
                CREATE TRIGGER fail_action BEFORE INSERT ON service_actions
                WHEN NEW.action_id = 'fail'
                BEGIN SELECT RAISE(ABORT, 'test failure'); END;
            """)
        with self.assertRaises(ServiceRecordConflict):
            self.store.commit(_body(1, snapshot={"status": "MUST_ROLL_BACK"},
                                    actions=[{"action_id": "fail"}]))
        restarted = ServiceRecordStore(self.path)
        self.assertEqual(restarted.get("tasks:owner-1", "owner-1"), original)
        self.assertEqual(self.counts(), (1, 1))

    def test_validation_does_not_create_record_or_receipts(self) -> None:
        invalid = [
            _body(expected_version=True), _body(expected_version=-1),
            _body(expected_version=2**63 - 1), _body(extra="unknown"),
            _body(service_id="../bad?query"), _body(principal=""),
            _body(snapshot=[]), _body(snapshot={"x": float("nan")}),
            _body(snapshot={"x": "a" * MAX_SNAPSHOT_BYTES}),
            _body(events=[{}]), _body(actions=[{}]),
            _body(events=[{"event_id": "same"}, {"event_id": "same"}]),
            _body(actions=[{"action_id": "same"}] * 65),
            _body(actions=[{"action_id": "a", "x": "a" * 8192}]),
        ]
        for body in invalid:
            with self.subTest(body=str(body)[:100]):
                with self.assertRaises(ServiceRecordError):
                    self.store.commit(body)
        with self.assertRaises(ServiceRecordNotFound):
            self.store.get("tasks:owner-1", "owner-1")
        self.assertEqual(self.counts(), (0, 0))

    def test_json_depth_is_bounded(self) -> None:
        value: dict = {}
        for _ in range(34):
            value = {"nested": value}
        with self.assertRaises(ServiceRecordError):
            self.store.commit(_body(snapshot=value))

    def test_opaque_snapshot_and_no_receipts_are_valid_and_not_aliased(self) -> None:
        body = _body(snapshot={"custom": {"unicode": "用户确认", "value": None}}, events=[], actions=[])
        committed = self.store.commit(body)
        body["snapshot"]["custom"]["unicode"] = "mutated"
        committed["snapshot"]["custom"]["unicode"] = "mutated-again"
        self.assertEqual(self.store.get("tasks:owner-1", "owner-1")["snapshot"]["custom"]["unicode"], "用户确认")
        self.assertEqual(self.counts(), (0, 0))
