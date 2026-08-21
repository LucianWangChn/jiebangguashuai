from __future__ import annotations

import unittest

from iot_gateway.contract import ContractMessage
from iot_gateway.state import StateStore


class StateStoreTests(unittest.TestCase):
    def test_rejects_non_increasing_sequence_in_same_boot(self) -> None:
        store = StateStore(stale_after_seconds=15)
        self.assertTrue(store.ingest(ContractMessage("cloud", _state(2))))
        self.assertFalse(store.ingest(ContractMessage("cloud", _state(2))))
        self.assertFalse(store.ingest(ContractMessage("cloud", _state(1))))
        self.assertEqual(store.snapshot()["device"]["seq"], 2)  # type: ignore[index]

    def test_snapshot_availability_is_gateway_owned(self) -> None:
        store = StateStore(stale_after_seconds=15)
        store.ingest(ContractMessage("cloud", _state(1)))
        snapshot = store.snapshot()
        self.assertEqual(snapshot["gateway"]["availability"], "ONLINE")  # type: ignore[index]
        self.assertNotIn("online", snapshot["device"])  # type: ignore[operator,index]
        store.set_offline(True)
        self.assertEqual(store.snapshot()["gateway"]["availability"], "OFFLINE")  # type: ignore[index]

    def test_event_unsubscribe_is_idempotent(self) -> None:
        store = StateStore(stale_after_seconds=15)
        received: list[dict[str, object]] = []
        unsubscribe = store.subscribe_events(received.append)
        self.assertEqual(store.event_subscriber_count(), 1)

        unsubscribe()
        unsubscribe()
        self.assertEqual(store.event_subscriber_count(), 0)
        self.assertTrue(store.ingest(ContractMessage("cloud", _event(1))))
        self.assertEqual(received, [])

    def test_old_boot_cannot_become_active_again(self) -> None:
        store = StateStore(stale_after_seconds=15)
        self.assertTrue(store.ingest(ContractMessage("cloud", _state(10, "boot-1"))))
        self.assertTrue(store.ingest(ContractMessage("cloud", _state(1, "boot-2"))))
        self.assertFalse(store.ingest(ContractMessage("cloud", _state(11, "boot-1"))))
        self.assertEqual(store.snapshot()["device"]["boot_id"], "boot-2")  # type: ignore[index]


def _state(seq: int, boot_id: str = "boot-1") -> dict[str, object]:
    return {
        "schema_version": "0.1-rc1",
        "type": "state",
        "device_id": "room_node_01",
        "boot_id": boot_id,
        "seq": seq,
        "uptime_ms": seq * 100,
        "sensors": {"motion_detected": False, "is_bright": True},
        "actuators": {"light": {"reported": {"power": "OFF"}}},
        "control_mode": "AUTO",
    }


def _event(seq: int) -> dict[str, object]:
    return {
        "schema_version": "0.1-rc1",
        "type": "event",
        "device_id": "room_node_01",
        "boot_id": "boot-1",
        "seq": seq,
        "uptime_ms": seq * 100,
        "name": "motion_changed",
        "data": {"from": False, "to": True},
    }
