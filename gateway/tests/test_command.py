from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any

from iot_gateway.command import CommandExecutor, CommandLedger, make_command
from iot_gateway.config import DeviceRoute, GatewayConfig


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.targets: list[tuple[str, str]] = []
        self.shadow_match = True
        self.response: dict[str, Any] = {
            "response": {"result_code": 0, "paras": {"result": "success"}}
        }
        self.delay_seconds = 0.0

    def send_command(
        self, _device_id: str, _service_id: str, name: str, args: dict[str, Any]
    ) -> dict[str, Any]:
        self.targets.append((_device_id, _service_id))
        self.calls.append((name, _service_id, dict(args)))
        if self.delay_seconds:
            time.sleep(self.delay_seconds)
        return self.response

    def wait_for_shadow(
        self, _device_id: str, _service_id: str, _expected: dict[str, Any]
    ) -> tuple[bool, dict[str, Any]]:
        return self.shadow_match, dict(_expected)


class CommandExecutorTests(unittest.TestCase):
    def test_same_request_is_executed_once_and_replayed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            fake = FakeClient()
            executor = CommandExecutor(
                fake,  # type: ignore[arg-type]
                _config(),
                CommandLedger(Path(temporary) / "ledger.json"),
            )
            command = make_command("room_node_01", "request-1", "set_light", {"power": "ON"})
            first = executor.execute(command)
            second = executor.execute(command)
        self.assertEqual(first, second)
        self.assertEqual(first["status"], "SUCCESS")
        self.assertEqual(len(fake.calls), 1)

    def test_same_request_with_different_command_is_conflict(self) -> None:
        fake = FakeClient()
        executor = CommandExecutor(fake, _config(), CommandLedger())  # type: ignore[arg-type]
        executor.execute(make_command("room_node_01", "same", "set_light", {"power": "ON"}))
        result = executor.execute(
            make_command("room_node_01", "same", "set_light", {"power": "OFF"})
        )
        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["error"]["code"], "REQUEST_ID_CONFLICT")
        self.assertEqual(len(fake.calls), 1)

    def test_ack_without_shadow_readback_is_unknown(self) -> None:
        fake = FakeClient()
        fake.shadow_match = False
        executor = CommandExecutor(fake, _config(), CommandLedger())  # type: ignore[arg-type]
        result = executor.execute(
            make_command("room_node_01", "request-2", "set_light", {"power": "OFF"})
        )
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["error"]["code"], "RESULT_TIMEOUT")

    def test_concurrent_retry_executes_device_command_once(self) -> None:
        fake = FakeClient()
        fake.delay_seconds = 0.05
        executor = CommandExecutor(fake, _config(), CommandLedger())  # type: ignore[arg-type]
        command = make_command("room_node_01", "concurrent", "set_light", {"power": "ON"})
        results: list[dict[str, Any]] = []
        threads = [
            threading.Thread(target=lambda: results.append(executor.execute(command)))
            for _ in range(2)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0], results[1])

    def test_stale_and_offline_commands_are_rejected_without_cloud_call(self) -> None:
        for availability, expected_code in (
            ("STALE", "STALE_STATE"),
            ("OFFLINE", "DEVICE_OFFLINE"),
        ):
            with self.subTest(availability=availability):
                fake = FakeClient()
                executor = CommandExecutor(  # type: ignore[arg-type]
                    fake, _config(), CommandLedger()
                )
                command = make_command(
                    "room_node_01", f"unavailable-{availability}", "set_light", {"power": "ON"}
                )
                result = executor.execute(command, availability=availability)
                replay = executor.execute(command, availability="ONLINE")
                self.assertEqual(result["status"], "FAILED")
                self.assertEqual(result["error"]["code"], expected_code)
                self.assertEqual(replay, result)
                self.assertEqual(fake.calls, [])

    def test_command_uses_the_target_logical_devices_explicit_cloud_route(self) -> None:
        fake = FakeClient()
        executor = CommandExecutor(
            fake, _multi_config(), CommandLedger()
        )  # type: ignore[arg-type]

        result = executor.execute(
            make_command("lamp_node_02", "route-2", "set_light", {"power": "ON"})
        )

        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(fake.targets, [("cloud-lamp-2", "lighting-v2")])


def _config() -> GatewayConfig:
    return GatewayConfig(
        endpoint="https://example.invalid",
        project_id="project",
        iam_endpoint="https://iam.invalid",
        iam_domain="domain",
        iam_user="user",
        iam_password="password",
        instance_id="instance",
        app_broker="broker.invalid",
        app_access_key="key",
        app_access_code="code",
        cloud_device_id="cloud-device",
        logical_device_id="room_node_01",
        product_id="product",
    )


def _multi_config() -> GatewayConfig:
    room = DeviceRoute(
        logical_device_id="room_node_01",
        cloud_device_id="cloud-device",
        product_id="product",
        service_id="smarthome",
        schema_version="0.1-rc1",
        property_topic="sensor_data",
        contract_topic="device_contract",
        command_enabled=True,
        primary=True,
    )
    lamp = DeviceRoute(
        logical_device_id="lamp_node_02",
        cloud_device_id="cloud-lamp-2",
        product_id="product-2",
        service_id="lighting-v2",
        schema_version="0.1-rc1",
        property_topic="lamp_2_properties",
        contract_topic="lamp_2_contract",
        command_enabled=True,
    )
    return GatewayConfig(
        endpoint="https://example.invalid",
        project_id="project",
        iam_endpoint="https://iam.invalid",
        iam_domain="domain",
        iam_user="user",
        iam_password="password",
        instance_id="instance",
        app_broker="broker.invalid",
        app_access_key="key",
        app_access_code="code",
        cloud_device_id=room.cloud_device_id,
        logical_device_id=room.logical_device_id,
        product_id=room.product_id,
        service_id=room.service_id,
        property_topic=room.property_topic,
        contract_topic=room.contract_topic,
        control_owner="agent",
        routes=(room, lamp),
    )
