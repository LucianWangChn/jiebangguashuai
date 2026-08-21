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
from iot_gateway.runtime import EvidenceWriter, GatewayRuntime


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


class _FailingSubscriber:
    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self.connected = threading.Event()

    def start(self) -> None:
        raise TimeoutError("mqtt unavailable")

    def stop(self) -> None:
        self.connected.clear()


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
        logical_device_id="room_node_01", cloud_device_id="cloud-device"
    )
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
