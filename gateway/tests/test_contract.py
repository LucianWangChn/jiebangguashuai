from __future__ import annotations

import json
import unittest
from pathlib import Path

from iot_gateway.contract import ContractCodec, ContractError


REPO_ROOT = Path(__file__).resolve().parents[2]


class ContractCodecTests(unittest.TestCase):
    def setUp(self) -> None:
        self.codec = ContractCodec(REPO_ROOT / "book/contracts/device-contract.schema.json")

    def test_parses_observed_property_forwarding_shape(self) -> None:
        report = self.codec.parse_property_report(
            json.dumps(
                {
                    "device_id": "cloud-device",
                    "services": [
                        {
                            "service_id": "smarthome",
                            "properties": {"power": "OFF", "presence": False},
                            "event_time": "20260821T095612Z",
                        }
                    ],
                }
            )
        )
        self.assertEqual(report.cloud_device_id, "cloud-device")
        self.assertEqual(report.properties, {"power": "OFF", "presence": False})

    def test_extracts_and_validates_contract_string(self) -> None:
        state = _state(seq=7)
        message = self.codec.parse_contract_message(
            json.dumps(
                {
                    "notify_data": {
                        "header": {"device_id": "cloud-device"},
                        "body": {"name": "device_contract", "content": json.dumps(state)},
                    }
                }
            )
        )
        self.assertEqual(message.cloud_device_id, "cloud-device")
        self.assertEqual(message.payload, state)

    def test_unwraps_iotda_message_and_firmware_envelopes(self) -> None:
        state = _state(seq=8)
        firmware_envelope = {
            "object_device_id": "cloud-device",
            "name": "device_contract",
            "content": json.dumps(state),
        }
        message = self.codec.parse_contract_message(
            json.dumps(
                {
                    "notify_data": {
                        "body": {
                            "event_time": "20260821T095612Z",
                            "content": json.dumps(firmware_envelope),
                        }
                    }
                }
            )
        )
        self.assertEqual(message.cloud_device_id, "cloud-device")
        self.assertEqual(message.payload["seq"], 8)
        self.assertEqual(message.event_time, "20260821T095612Z")

    def test_rejects_contract_that_does_not_match_schema(self) -> None:
        with self.assertRaises(ContractError):
            self.codec.parse_contract_message(json.dumps({"content": "{\"type\":\"state\"}"}))

    def test_device_uplink_rejects_agent_command_payload(self) -> None:
        command = {
            "schema_version": "0.1-rc1",
            "type": "command",
            "request_id": "contract-test-1",
            "device_id": "room_node_01",
            "command": "set_light",
            "args": {"power": "ON"},
        }
        with self.assertRaisesRegex(
            ContractError, "device message must be state, event or command_result"
        ):
            self.codec.parse_contract_message(json.dumps({"content": command}))


def _state(seq: int = 1) -> dict[str, object]:
    return {
        "schema_version": "0.1-rc1",
        "type": "state",
        "device_id": "room_node_01",
        "boot_id": "boot-test",
        "seq": seq,
        "uptime_ms": 1000,
        "sensors": {"motion_detected": True, "is_bright": False},
        "actuators": {"light": {"reported": {"power": "ON"}}},
        "control_mode": "REMOTE",
    }
