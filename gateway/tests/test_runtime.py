from __future__ import annotations

import json
import queue
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from iot_gateway.command import make_command
from iot_gateway.config import DeviceRoute
from iot_gateway.contract import ContractMessage, PropertyReport
from iot_gateway.runtime import EvidenceWriter, GatewayRuntime, GatewayShutdownError


class _FakeState:
    def __init__(self) -> None:
        self.offline = False

    def snapshot(self) -> dict[str, Any]:
        availability = "OFFLINE" if self.offline else "ONLINE"
        return {"device": {"seq": 1}, "gateway": {"availability": availability}}

    def set_offline(self, offline: bool) -> None:
        self.offline = offline


class _FakeExecutor:
    def __init__(self) -> None:
        self.commands: list[dict[str, Any]] = []

    def execute(self, command: dict[str, Any]) -> dict[str, Any]:
        self.commands.append(command)
        if command["command"] == "set_control_mode":
            reported = {"control_mode": command["args"]["mode"]}
        else:
            reported = {"light": {"power": command["args"]["power"]}}
        return {
            "request_id": command["request_id"],
            "status": "SUCCESS",
            "result": {"reported": reported},
        }


class _ModeResultExecutor(_FakeExecutor):
    def __init__(self, **mode_statuses: str) -> None:
        super().__init__()
        self.mode_statuses = mode_statuses

    def execute(self, command: dict[str, Any]) -> dict[str, Any]:
        self.commands.append(command)
        mode = str(command.get("args", {}).get("mode", ""))
        status = self.mode_statuses.get(mode, "SUCCESS")
        if status == "SUCCESS":
            return {
                "request_id": command["request_id"],
                "status": "SUCCESS",
                "result": {"reported": {"control_mode": mode}},
            }
        return {
            "request_id": command["request_id"],
            "status": status,
            "error": {"code": "RESULT_TIMEOUT", "message": f"{mode} unconfirmed"},
        }


class _PerDeviceModeResultExecutor(_FakeExecutor):
    def __init__(self, **device_statuses: str) -> None:
        super().__init__()
        self.device_statuses = device_statuses

    def execute(self, command: dict[str, Any]) -> dict[str, Any]:
        self.commands.append(command)
        status = self.device_statuses.get(str(command.get("device_id", "")), "SUCCESS")
        if status == "SUCCESS":
            return {
                "request_id": command["request_id"],
                "status": "SUCCESS",
                "result": {"reported": {"control_mode": command["args"]["mode"]}},
            }
        return {
            "request_id": command["request_id"],
            "status": status,
            "error": {"code": "RESULT_TIMEOUT", "message": "AUTO unconfirmed"},
        }


class _FailingSubscriber:
    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self.connected = threading.Event()

    def start(self) -> None:
        raise TimeoutError("mqtt unavailable")

    def stop(self) -> None:
        self.connected.clear()


class _PassiveSubscriber:
    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self.connected = threading.Event()

    def start(self) -> None:
        self.connected.set()

    def stop(self) -> None:
        self.connected.clear()


class _InterruptingSubscriber(_PassiveSubscriber):
    def start(self) -> None:
        raise KeyboardInterrupt()


class _StopFailingSubscriber(_PassiveSubscriber):
    def stop(self) -> None:
        self.connected.clear()
        raise RuntimeError("subscriber stop failed")


class _EventFailingEvidence(EvidenceWriter):
    def __init__(self, root: Path, failed_event: str) -> None:
        super().__init__(root)
        self.failed_event = failed_event

    def write(self, event: str, data: dict[str, Any]) -> None:
        if event == self.failed_event:
            raise OSError(f"cannot write {event}")
        super().write(event, data)


class _LatePolicyWorker:
    def __init__(self, executor: _FakeExecutor) -> None:
        self.executor = executor
        self.join_timeouts: list[float | None] = []
        self.alive = True

    def is_alive(self) -> bool:
        return self.alive

    def join(self, timeout: float | None = None) -> None:
        self.join_timeouts.append(timeout)
        if timeout is None:
            self.executor.execute(
                make_command(
                    "room_node_01", "late-policy", "set_light", {"power": "ON"}
                )
            )
            self.alive = False


class GatewayRuntimeFileTests(unittest.TestCase):
    def test_concurrent_status_writes_are_atomic(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runtime = _runtime(Path(temporary))
            errors: list[Exception] = []

            def write_status() -> None:
                try:
                    for _ in range(20):
                        runtime._write_status()
                except Exception as exc:  # pragma: no cover - asserted below
                    errors.append(exc)

            threads = [threading.Thread(target=write_status) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

            self.assertEqual(errors, [])
            status = json.loads((Path(temporary) / "status.json").read_text(encoding="utf-8"))
            self.assertEqual(status["snapshot"]["device"]["seq"], 1)

    def test_status_replace_retries_windows_sharing_violation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime = _runtime(root)
            original_replace = Path.replace
            attempts = 0

            def flaky_replace(source: Path, target: Path) -> Path:
                nonlocal attempts
                attempts += 1
                if attempts < 3:
                    raise PermissionError("sharing violation")
                return original_replace(source, target)

            with patch.object(Path, "replace", flaky_replace):
                runtime._write_status()

            self.assertEqual(attempts, 3)
            status = json.loads((root / "status.json").read_text(encoding="utf-8"))
            self.assertEqual(status["snapshot"]["gateway"]["availability"], "ONLINE")

    def test_presence_command_success_writes_acceptance_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime = _runtime(root)
            observation = {"presence": True, "power": "OFF", "source": "TEST"}
            result = {
                "request_id": "presence-1",
                "status": "SUCCESS",
                "decision": "PRESENCE_TO_LIGHT",
                "desired_power": "ON",
            }

            runtime._record_presence_roundtrip(observation, result)

            evidence_path = root / "evidence" / "presence-roundtrip.json"
            evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
            self.assertEqual(evidence["observation"], observation)
            self.assertEqual(evidence["command_result"], result)
            self.assertTrue(runtime._status["presence_roundtrip_verified"])
            self.assertEqual(
                runtime._status["presence_roundtrip_evidence"], str(evidence_path)
            )

    def test_duplicate_topic_observations_issue_one_light_command(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runtime = _runtime(Path(temporary))
            executor = _FakeExecutor()
            runtime.executor = executor
            runtime.stop_event = threading.Event()
            runtime._observations = queue.Queue(maxsize=32)
            runtime._last_policy_presence = None
            runtime._last_policy_target = ""
            runtime._last_policy_success_at = 0.0
            worker = threading.Thread(target=runtime._policy_loop)
            worker.start()
            observation = {"presence": True, "power": "OFF", "source": "TEST"}
            runtime._observations.put(dict(observation))
            runtime._observations.put(dict(observation))
            deadline = time.monotonic() + 1
            while len(executor.commands) < 1 and time.monotonic() < deadline:
                time.sleep(0.01)
            time.sleep(0.1)
            runtime.stop_event.set()
            worker.join(timeout=1)
            self.assertEqual(len(executor.commands), 1)
            self.assertEqual(executor.commands[0]["args"], {"power": "ON"})

    def test_start_failure_restores_auto(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            config = SimpleNamespace(
                logical_device_id="room_node_01",
                cloud_device_id="cloud-device",
                stale_after_seconds=15,
                control_owner="presence_policy",
                require_device=lambda: None,
            )
            executor = _FakeExecutor()
            with patch("iot_gateway.runtime.ApplicationSubscriber", _FailingSubscriber):
                runtime = GatewayRuntime(
                    config,  # type: ignore[arg-type]
                    SimpleNamespace(),  # type: ignore[arg-type]
                    executor,  # type: ignore[arg-type]
                    Path(temporary),
                )
                with self.assertRaisesRegex(TimeoutError, "mqtt unavailable"):
                    runtime.start()
            modes = [
                item["args"]["mode"]
                for item in executor.commands
                if item["command"] == "set_control_mode"
            ]
            self.assertEqual(modes, ["REMOTE", "AUTO"])

    def test_remote_unknown_is_rolled_back_to_auto(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executor = _ModeResultExecutor(REMOTE="UNKNOWN")
            with patch("iot_gateway.runtime.ApplicationSubscriber", _PassiveSubscriber):
                runtime = GatewayRuntime(
                    _runtime_config(),  # type: ignore[arg-type]
                    SimpleNamespace(),  # type: ignore[arg-type]
                    executor,  # type: ignore[arg-type]
                    root,
                )
                with self.assertRaisesRegex(RuntimeError, "failed to confirm REMOTE"):
                    runtime.start()

            modes = [item["args"]["mode"] for item in executor.commands]
            self.assertEqual(modes, ["REMOTE", "AUTO"])
            status = json.loads((root / "status.json").read_text(encoding="utf-8"))
            self.assertEqual(status["restore_result"]["status"], "SUCCESS")

    def test_start_status_failure_rolls_back_and_restores_auto(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executor = _FakeExecutor()
            with patch("iot_gateway.runtime.ApplicationSubscriber", _PassiveSubscriber):
                runtime = GatewayRuntime(
                    _runtime_config(),  # type: ignore[arg-type]
                    SimpleNamespace(),  # type: ignore[arg-type]
                    executor,  # type: ignore[arg-type]
                    root,
                )
            original_write_status = runtime._write_status
            writes = 0

            def fail_first_status_write() -> None:
                nonlocal writes
                writes += 1
                if writes == 1:
                    raise OSError("status disk unavailable")
                original_write_status()

            with patch.object(runtime, "_write_status", fail_first_status_write):
                with self.assertRaisesRegex(RuntimeError, "gateway startup failed"):
                    runtime.start()

            modes = [item["args"]["mode"] for item in executor.commands]
            self.assertEqual(modes, ["REMOTE", "AUTO"])
            status = json.loads((root / "status.json").read_text(encoding="utf-8"))
            self.assertEqual(status["restore_result"]["status"], "SUCCESS")

    def test_start_evidence_failure_rolls_back_and_restores_auto(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executor = _FakeExecutor()
            with patch("iot_gateway.runtime.ApplicationSubscriber", _PassiveSubscriber):
                runtime = GatewayRuntime(
                    _runtime_config(),  # type: ignore[arg-type]
                    SimpleNamespace(),  # type: ignore[arg-type]
                    executor,  # type: ignore[arg-type]
                    root,
                )
            runtime.evidence = _EventFailingEvidence(
                root / "evidence", "GATEWAY_STARTED"
            )
            with self.assertRaisesRegex(RuntimeError, "gateway startup failed"):
                runtime.start()

            modes = [item["args"]["mode"] for item in executor.commands]
            self.assertEqual(modes, ["REMOTE", "AUTO"])
            status = json.loads((root / "status.json").read_text(encoding="utf-8"))
            self.assertEqual(status["restore_result"]["status"], "SUCCESS")

    def test_keyboard_interrupt_during_start_restores_auto(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            executor = _FakeExecutor()
            with patch(
                "iot_gateway.runtime.ApplicationSubscriber", _InterruptingSubscriber
            ):
                runtime = GatewayRuntime(
                    _runtime_config(),  # type: ignore[arg-type]
                    SimpleNamespace(),  # type: ignore[arg-type]
                    executor,  # type: ignore[arg-type]
                    Path(temporary),
                )
                with self.assertRaises(KeyboardInterrupt):
                    runtime.start()

            modes = [item["args"]["mode"] for item in executor.commands]
            self.assertEqual(modes, ["REMOTE", "AUTO"])

    def test_subscriber_stop_failure_does_not_block_auto(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executor = _FakeExecutor()
            with patch(
                "iot_gateway.runtime.ApplicationSubscriber", _StopFailingSubscriber
            ):
                runtime = GatewayRuntime(
                    _runtime_config(),  # type: ignore[arg-type]
                    SimpleNamespace(),  # type: ignore[arg-type]
                    executor,  # type: ignore[arg-type]
                    root,
                )
                runtime.start()
                with self.assertRaisesRegex(
                    GatewayShutdownError, "subscriber.stop"
                ):
                    runtime.stop()

            modes = [item["args"]["mode"] for item in executor.commands]
            self.assertEqual(modes, ["REMOTE", "AUTO"])
            status = json.loads((root / "status.json").read_text(encoding="utf-8"))
            self.assertEqual(status["restore_result"]["status"], "SUCCESS")
            self.assertIn("subscriber.stop", status["cleanup_errors"][0])

    def test_stop_waits_for_policy_worker_before_restoring_auto(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            executor = _FakeExecutor()
            with patch("iot_gateway.runtime.ApplicationSubscriber", _PassiveSubscriber):
                runtime = GatewayRuntime(
                    _runtime_config(),  # type: ignore[arg-type]
                    SimpleNamespace(),  # type: ignore[arg-type]
                    executor,  # type: ignore[arg-type]
                    Path(temporary),
                )
            worker = _LatePolicyWorker(executor)
            runtime._worker = worker  # type: ignore[assignment]
            runtime.stop()

            self.assertEqual(worker.join_timeouts, [None])
            self.assertEqual(
                [(item["command"], item["args"]) for item in executor.commands],
                [
                    ("set_light", {"power": "ON"}),
                    ("set_control_mode", {"mode": "AUTO"}),
                ],
            )

    def test_restore_unknown_raises_and_preserves_status_and_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            executor = _ModeResultExecutor(AUTO="UNKNOWN")
            with patch("iot_gateway.runtime.ApplicationSubscriber", _PassiveSubscriber):
                runtime = GatewayRuntime(
                    _runtime_config(),  # type: ignore[arg-type]
                    SimpleNamespace(),  # type: ignore[arg-type]
                    executor,  # type: ignore[arg-type]
                    root,
                )
                runtime.start()
                with self.assertRaisesRegex(
                    GatewayShutdownError, "AUTO restoration was not confirmed"
                ):
                    runtime.stop()
                command_count = len(executor.commands)
                with self.assertRaises(GatewayShutdownError):
                    runtime.stop()

            self.assertEqual(len(executor.commands), command_count)
            status = json.loads((root / "status.json").read_text(encoding="utf-8"))
            self.assertEqual(status["restore_result"]["status"], "UNKNOWN")
            evidence = (root / "evidence" / "gateway.jsonl").read_text(
                encoding="utf-8"
            )
            self.assertIn('"event":"CONTROL_MODE_AUTO"', evidence)

    def test_agent_control_owner_starts_without_remote_or_presence_worker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            config = SimpleNamespace(
                logical_device_id="room_node_01",
                cloud_device_id="cloud-device",
                stale_after_seconds=15,
                control_owner="agent",
                require_device=lambda: None,
            )
            executor = _FakeExecutor()
            with patch("iot_gateway.runtime.ApplicationSubscriber", _PassiveSubscriber):
                runtime = GatewayRuntime(
                    config,  # type: ignore[arg-type]
                    SimpleNamespace(),  # type: ignore[arg-type]
                    executor,  # type: ignore[arg-type]
                    Path(temporary),
                )
                runtime.start()
                runtime._observations.put(
                    {"presence": True, "power": "OFF", "source": "TEST"}
                )
                time.sleep(0.05)
                self.assertIsNone(runtime._worker)
                self.assertEqual(executor.commands, [])
                self.assertEqual(runtime.public_status()["control_owner"], "agent")
                runtime.stop(restore_auto=False)

            self.assertEqual(len(executor.commands), 1)
            self.assertEqual(executor.commands[0]["command"], "set_control_mode")
            self.assertEqual(executor.commands[0]["args"], {"mode": "AUTO"})

    def test_agent_shutdown_restores_every_command_enabled_lighting_route(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            routes = _two_lighting_routes()
            config = SimpleNamespace(
                logical_device_id=routes[0].logical_device_id,
                cloud_device_id=routes[0].cloud_device_id,
                service_id=routes[0].service_id,
                stale_after_seconds=15,
                control_owner="agent",
                routes=routes,
                require_device=lambda: None,
            )
            executor = _FakeExecutor()
            with patch("iot_gateway.runtime.ApplicationSubscriber", _PassiveSubscriber):
                runtime = GatewayRuntime(
                    config,  # type: ignore[arg-type]
                    SimpleNamespace(),  # type: ignore[arg-type]
                    executor,  # type: ignore[arg-type]
                    Path(temporary),
                )
                runtime.start()
                runtime.stop(restore_auto=False)

            self.assertEqual(
                [(item["device_id"], item["args"]) for item in executor.commands],
                [
                    (routes[0].logical_device_id, {"mode": "AUTO"}),
                    (routes[1].logical_device_id, {"mode": "AUTO"}),
                ],
            )
            status = json.loads(
                (Path(temporary) / "status.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                set(status["restore_results_by_device"]),
                {routes[0].logical_device_id, routes[1].logical_device_id},
            )
            self.assertEqual(status["restore_result"]["status"], "SUCCESS")

    def test_agent_shutdown_fails_if_any_lighting_route_auto_is_unconfirmed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            routes = _two_lighting_routes()
            config = SimpleNamespace(
                logical_device_id=routes[0].logical_device_id,
                cloud_device_id=routes[0].cloud_device_id,
                service_id=routes[0].service_id,
                stale_after_seconds=15,
                control_owner="agent",
                routes=routes,
                require_device=lambda: None,
            )
            executor = _PerDeviceModeResultExecutor(**{routes[1].logical_device_id: "UNKNOWN"})
            with patch("iot_gateway.runtime.ApplicationSubscriber", _PassiveSubscriber):
                runtime = GatewayRuntime(
                    config,  # type: ignore[arg-type]
                    SimpleNamespace(),  # type: ignore[arg-type]
                    executor,  # type: ignore[arg-type]
                    Path(temporary),
                )
                runtime.start()
                with self.assertRaisesRegex(
                    GatewayShutdownError,
                    routes[1].logical_device_id,
                ):
                    runtime.stop(restore_auto=False)

            status = json.loads(
                (Path(temporary) / "status.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                status["restore_results_by_device"][routes[0].logical_device_id]["status"],
                "SUCCESS",
            )
            self.assertEqual(
                status["restore_results_by_device"][routes[1].logical_device_id]["status"],
                "UNKNOWN",
            )

    def test_agent_inputs_do_not_enter_presence_policy_queue(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            config = SimpleNamespace(
                logical_device_id="room_node_01",
                cloud_device_id="cloud-device",
                service_id="smarthome",
                stale_after_seconds=15,
                control_owner="agent",
                require_device=lambda: None,
            )
            codec = SimpleNamespace(
                parse_property_report=lambda _raw: PropertyReport(
                    cloud_device_id="cloud-device",
                    service_id="smarthome",
                    properties={"presence": True, "power": "OFF"},
                ),
                parse_contract_message=lambda _raw: ContractMessage(
                    cloud_device_id="cloud-device", payload=_device_state()
                ),
            )
            executor = _FakeExecutor()
            with patch("iot_gateway.runtime.ApplicationSubscriber", _PassiveSubscriber):
                runtime = GatewayRuntime(
                    config,  # type: ignore[arg-type]
                    codec,  # type: ignore[arg-type]
                    executor,  # type: ignore[arg-type]
                    Path(temporary),
                )
            runtime._on_property(b"property")
            runtime._on_contract(b"contract")

            self.assertTrue(runtime._observations.empty())
            self.assertEqual(executor.commands, [])

    def test_mqtt_recovery_clears_transient_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runtime = _runtime(Path(temporary))
            connected = threading.Event()
            connected.set()
            runtime._subscriber = SimpleNamespace(connected=connected)
            runtime._status.update(
                {
                    "mqtt_connected": True,
                    "last_error": "",
                    "last_error_at": "",
                    "last_recovered_at": "",
                    "error_count": 0,
                }
            )
            runtime._on_error("MQTTS disconnected: Keep alive timeout")
            connected.clear()
            runtime.refresh_connection_status()
            self.assertEqual(runtime.state.snapshot()["gateway"]["availability"], "OFFLINE")
            connected.set()
            runtime.refresh_connection_status()

            self.assertTrue(runtime._status["mqtt_connected"])
            self.assertEqual(runtime.state.snapshot()["gateway"]["availability"], "ONLINE")
            self.assertEqual(runtime._status["last_error"], "")
            self.assertTrue(runtime._status["last_error_at"])
            self.assertTrue(runtime._status["last_recovered_at"])
            self.assertEqual(runtime._status["error_count"], 1)


def _runtime(root: Path) -> GatewayRuntime:
    runtime = object.__new__(GatewayRuntime)
    runtime.local_root = root
    runtime.config = SimpleNamespace(
        logical_device_id="room_node_01",
        cloud_device_id="cloud-device",
        control_owner="presence_policy",
    )
    runtime.control_owner = "presence_policy"
    runtime.state = _FakeState()
    runtime.evidence = EvidenceWriter(root / "evidence")
    runtime._status_lock = threading.Lock()
    runtime._status_file_lock = threading.Lock()
    runtime._status = {
        "last_policy_result": None,
        "presence_roundtrip_verified": False,
        "presence_roundtrip_evidence": "",
    }
    return runtime


def _device_state() -> dict[str, object]:
    return {
        "schema_version": "0.1-rc1",
        "type": "state",
        "device_id": "room_node_01",
        "boot_id": "boot-test",
        "seq": 1,
        "uptime_ms": 100,
        "sensors": {"motion_detected": True, "is_bright": False},
        "actuators": {"light": {"reported": {"power": "OFF"}}},
        "control_mode": "AUTO",
    }


def _runtime_config(control_owner: str = "presence_policy") -> SimpleNamespace:
    return SimpleNamespace(
        logical_device_id="room_node_01",
        cloud_device_id="cloud-device",
        service_id="smarthome",
        stale_after_seconds=15,
        control_owner=control_owner,
        require_device=lambda: None,
    )


def _two_lighting_routes() -> tuple[DeviceRoute, DeviceRoute]:
    return (
        DeviceRoute(
            logical_device_id="light_primary",
            cloud_device_id="cloud-primary",
            product_id="product",
            service_id="lighting-primary",
            schema_version="0.1-rc1",
            property_topic="properties-primary",
            contract_topic="contract-primary",
            command_enabled=True,
            primary=True,
        ),
        DeviceRoute(
            logical_device_id="light_secondary",
            cloud_device_id="cloud-secondary",
            product_id="product",
            service_id="lighting-secondary",
            schema_version="0.1-rc1",
            property_topic="properties-secondary",
            contract_topic="contract-secondary",
            command_enabled=True,
        ),
    )
