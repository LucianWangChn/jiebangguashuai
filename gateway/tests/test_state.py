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


def _state(seq: int) -> dict[str, object]:
    return {
        "schema_version": "0.1-rc1",
        "type": "state",
        "device_id": "room_node_01",
        "boot_id": "boot-1",
        "seq": seq,
        "uptime_ms": seq * 100,
        "sensors": {"motion_detected": False, "is_bright": True},
        "actuators": {"light": {"reported": {"power": "OFF"}}},
        "control_mode": "AUTO",
    }
