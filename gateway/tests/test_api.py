from __future__ import annotations

import http.client
import json
import socket
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from iot_gateway.api import GatewayApiServer
from iot_gateway.contract import ContractCodec, ContractMessage
from iot_gateway.state import StateStore


REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "book" / "contracts" / "device-contract.schema.json"


class _FakeExecutor:
    def __init__(self) -> None:
        self.commands: list[dict[str, Any]] = []

    def execute(
        self, command: dict[str, Any], availability: str | None = None
    ) -> dict[str, Any]:
        self.commands.append(command)
        if availability in ("STALE", "OFFLINE"):
            code = "STALE_STATE" if availability == "STALE" else "DEVICE_OFFLINE"
            return {
                "request_id": command["request_id"],
                "status": "FAILED",
                "error": {"code": code, "message": f"availability={availability}"},
            }
        if command["command"] == "set_light":
            reported = {"light": {"power": command["args"]["power"]}}
        else:
            reported = {"control_mode": command["args"]["mode"]}
        return {
            "request_id": command["request_id"],
            "status": "SUCCESS",
            "result": {"reported": reported},
        }


class _BlockingExecutor(_FakeExecutor):
    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def execute(
        self, command: dict[str, Any], availability: str | None = None
    ) -> dict[str, Any]:
        self.entered.set()
        if not self.release.wait(timeout=3):
            raise TimeoutError("test executor was not released")
        return super().execute(command, availability)


class _FakeRuntime:
    def __init__(self, control_owner: str = "agent") -> None:
        self.control_owner = control_owner
        self.config = SimpleNamespace(
            logical_device_id="room_node_01", control_owner=control_owner
        )
        self.codec = ContractCodec(SCHEMA_PATH)
        self.state = StateStore(stale_after_seconds=15)
        self.state.ingest(ContractMessage("cloud", _state(1)))

    def public_status(self) -> dict[str, Any]:
        return {
            "control_owner": self.control_owner,
            "mqtt_connected": True,
            "snapshot": self.state.snapshot(),
        }


class GatewayApiTests(unittest.TestCase):
    def test_health_reports_runtime_control_owner_for_agent_admission(self) -> None:
        for control_owner in ("agent", "presence_policy"):
            with self.subTest(control_owner=control_owner):
                with _running_server(control_owner=control_owner) as (server, _runtime):
                    status, health = _json_request(server, "GET", "/health")
                    self.assertEqual(status, 200)
                    self.assertIs(health["ok"], True)
                    self.assertEqual(
                        health["gateway"]["control_owner"], control_owner
                    )

    def test_presence_policy_rejects_command_before_admission_and_executor(self) -> None:
        executor = _FakeExecutor()
        running = _RunningServer(
            "", 0.1, executor, control_owner="presence_policy"
        )
        server, _runtime = running.__enter__()
        client = socket.create_connection(server.address, timeout=2)
        try:
            with patch.object(
                server._command_admission,
                "try_enter",
                side_effect=AssertionError("command admission must not be entered"),
            ):
                # Announce a body but deliberately send none. A response proves
                # the ownership fence runs before the handler reads rfile.
                headers = (
                    "POST /v1/commands HTTP/1.1\r\n"
                    f"Host: {server.address[0]}:{server.address[1]}\r\n"
                    "Content-Type: application/json\r\n"
                    "Content-Length: 4096\r\n"
                    "Connection: keep-alive\r\n\r\n"
                ).encode("ascii")
                client.sendall(headers)
                response = http.client.HTTPResponse(client)
                response.begin()
                body = json.loads(response.read().decode("utf-8"))

            self.assertEqual(response.status, 409)
            self.assertEqual(response.getheader("Connection"), "close")
            self.assertEqual(body["control_owner"], "presence_policy")
            self.assertIn("not executed", body["error"])
            self.assertEqual(executor.commands, [])
        finally:
            client.close()
            running.__exit__()

    def test_existing_state_and_command_interfaces_remain_available(self) -> None:
        with _running_server() as (server, _runtime):
            status, snapshot = _json_request(server, "GET", "/v1/devices/room_node_01/state")
            self.assertEqual(status, 200)
            self.assertEqual(snapshot["device"]["device_id"], "room_node_01")

            command = {
                "schema_version": "0.1-rc1",
                "type": "command",
                "request_id": "api-test-1",
                "device_id": "room_node_01",
                "command": "set_light",
                "args": {"power": "ON"},
            }
            status, result = _json_request(server, "POST", "/v1/commands", command)
            self.assertEqual(status, 200)
            self.assertEqual(result["status"], "SUCCESS")

    def test_sse_pushes_complete_schema_validated_device_event(self) -> None:
        with _running_server() as (server, runtime):
            connection, response = _open_events(server)
            try:
                event = _event(2)
                self.assertTrue(runtime.state.ingest(ContractMessage("cloud", event)))
                received = _read_sse_event(response)
                self.assertEqual(received["id"], "boot-1:2")
                self.assertEqual(received["event"], "motion_changed")
                self.assertEqual(received["data"], event)
                runtime.codec.validate_device_event(received["data"])
            finally:
                response.close()
                connection.close()

    def test_sse_drops_event_that_does_not_match_frozen_schema(self) -> None:
        with _running_server(heartbeat=0.05) as (server, runtime):
            connection, response = _open_events(server)
            try:
                invalid = _event(2)
                invalid["name"] = "invented_event"
                runtime.state.ingest(ContractMessage("cloud", invalid))
                self.assertEqual(response.readline().decode("utf-8").strip(), ": heartbeat")
                self.assertEqual(response.readline(), b"\n")

                valid = _event(3)
                runtime.state.ingest(ContractMessage("cloud", valid))
                self.assertEqual(_read_sse_event(response)["data"], valid)
            finally:
                response.close()
                connection.close()

    def test_sse_rejects_unknown_device(self) -> None:
        with _running_server() as (server, runtime):
            status, body = _json_request(
                server,
                "GET",
                "/v1/devices/not-configured/events",
                headers={"Accept": "text/event-stream"},
            )
            self.assertEqual(status, 404)
            self.assertEqual(body, {"error": "unknown device"})
            self.assertEqual(runtime.state.event_subscriber_count(), 0)

    def test_sse_requires_bearer_token_when_configured(self) -> None:
        with _running_server(token="test-token") as (server, runtime):
            status, body = _json_request(
                server,
                "GET",
                "/v1/devices/room_node_01/events",
                headers={"Accept": "text/event-stream"},
            )
            self.assertEqual(status, 401)
            self.assertEqual(body, {"error": "unauthorized"})
            self.assertEqual(runtime.state.event_subscriber_count(), 0)

            connection, response = _open_events(server, token="test-token")
            try:
                event = _event(2)
                runtime.state.ingest(ContractMessage("cloud", event))
                self.assertEqual(_read_sse_event(response)["data"], event)
            finally:
                response.close()
                connection.close()

    def test_sse_supports_multiple_independent_subscribers(self) -> None:
        with _running_server() as (server, runtime):
            connection_a, response_a = _open_events(server)
            connection_b, response_b = _open_events(server)
            try:
                self.assertEqual(runtime.state.event_subscriber_count(), 2)
                event = _event(2)
                runtime.state.ingest(ContractMessage("cloud", event))
                self.assertEqual(_read_sse_event(response_a)["data"], event)
                self.assertEqual(_read_sse_event(response_b)["data"], event)
            finally:
                response_a.close()
                connection_a.close()
                response_b.close()
                connection_b.close()

    def test_sse_disconnect_cleans_up_subscription(self) -> None:
        with _running_server(heartbeat=0.05) as (server, runtime):
            connection, response = _open_events(server)
            self.assertEqual(runtime.state.event_subscriber_count(), 1)
            response.close()
            connection.close()
            deadline = time.monotonic() + 2
            while runtime.state.event_subscriber_count() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(runtime.state.event_subscriber_count(), 0)

    def test_sse_emits_heartbeat_without_mixing_state_messages(self) -> None:
        with _running_server(heartbeat=0.05) as (server, runtime):
            connection, response = _open_events(server)
            try:
                runtime.state.ingest(ContractMessage("cloud", _state(2)))
                line = response.readline().decode("utf-8").strip()
                self.assertEqual(line, ": heartbeat")
                self.assertEqual(response.readline(), b"\n")
            finally:
                response.close()
                connection.close()

    def test_stop_fences_request_that_finishes_uploading_after_shutdown(self) -> None:
        executor = _FakeExecutor()
        running = _RunningServer("", 0.1, executor)
        server, _runtime = running.__enter__()
        client = socket.create_connection(server.address, timeout=2)
        try:
            command = _command("partial-body-1")
            encoded = json.dumps(command).encode("utf-8")
            split = len(encoded) // 2
            headers = (
                "POST /v1/commands HTTP/1.1\r\n"
                f"Host: {server.address[0]}:{server.address[1]}\r\n"
                "Content-Type: application/json\r\n"
                f"Content-Length: {len(encoded)}\r\n"
                "Connection: close\r\n\r\n"
            ).encode("ascii")
            client.sendall(headers + encoded[:split])
            self.assertTrue(server.post_started.wait(timeout=2))

            stopped = threading.Event()

            def stop_server() -> None:
                server.stop()
                stopped.set()

            stopper = threading.Thread(target=stop_server)
            stopper.start()
            deadline = time.monotonic() + 2
            while server.accepting_commands and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertFalse(server.accepting_commands)

            client.sendall(encoded[split:])
            response = http.client.HTTPResponse(client)
            response.begin()
            body = json.loads(response.read().decode("utf-8"))
            stopper.join(timeout=2)

            self.assertEqual(response.status, 503)
            self.assertIn("not executed", body["error"])
            self.assertEqual(executor.commands, [])
            self.assertTrue(stopped.is_set())
        finally:
            client.close()
            running.__exit__()

    def test_stop_waits_for_already_admitted_command(self) -> None:
        executor = _BlockingExecutor()
        running = _RunningServer("", 0.1, executor)
        server, _runtime = running.__enter__()
        result: list[tuple[int, dict[str, Any]]] = []
        request_error: list[BaseException] = []

        def issue_command() -> None:
            try:
                result.append(
                    _json_request(server, "POST", "/v1/commands", _command("drain-1"))
                )
            except BaseException as exc:  # pragma: no cover - asserted below
                request_error.append(exc)

        requester = threading.Thread(target=issue_command)
        requester.start()
        self.assertTrue(executor.entered.wait(timeout=2))

        stopped = threading.Event()

        def stop_server() -> None:
            server.stop()
            stopped.set()

        stopper = threading.Thread(target=stop_server)
        stopper.start()
        deadline = time.monotonic() + 2
        while server.accepting_commands and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(server.accepting_commands)
        self.assertFalse(stopped.wait(timeout=0.1))

        executor.release.set()
        stopper.join(timeout=2)
        requester.join(timeout=2)
        running.__exit__()

        self.assertTrue(stopped.is_set())
        self.assertEqual(request_error, [])
        self.assertEqual(result[0][0], 200)
        self.assertEqual(result[0][1]["status"], "SUCCESS")
        self.assertEqual(len(executor.commands), 1)

    def test_stop_drains_admitted_command_even_when_server_close_fails(self) -> None:
        executor = _BlockingExecutor()
        running = _RunningServer("", 0.1, executor)
        server, _runtime = running.__enter__()
        request_error: list[BaseException] = []
        stop_error: list[BaseException] = []
        stopped = threading.Event()

        def issue_command() -> None:
            try:
                _json_request(server, "POST", "/v1/commands", _command("drain-close-error"))
            except BaseException as exc:
                request_error.append(exc)

        requester = threading.Thread(target=issue_command)
        requester.start()
        self.assertTrue(executor.entered.wait(timeout=2))

        original_server_close = server._server.server_close

        def stop_server() -> None:
            try:
                server.stop()
            except BaseException as exc:
                stop_error.append(exc)
            finally:
                stopped.set()

        try:
            with patch.object(
                server._server, "server_close", side_effect=OSError("close failed")
            ):
                stopper = threading.Thread(target=stop_server)
                stopper.start()
                deadline = time.monotonic() + 2
                while server.accepting_commands and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertFalse(server.accepting_commands)
                self.assertFalse(stopped.wait(timeout=0.1))

                executor.release.set()
                stopper.join(timeout=2)
                requester.join(timeout=2)
        finally:
            original_server_close()

        self.assertTrue(stopped.is_set())
        self.assertEqual(request_error, [])
        self.assertEqual(len(stop_error), 1)
        self.assertIn("server close failed", str(stop_error[0]))
        self.assertEqual(len(executor.commands), 1)


class _ObservableGatewayApiServer(GatewayApiServer):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.post_started = threading.Event()
        super().__init__(*args, **kwargs)

    def _handler_class(self) -> type[Any]:
        handler = super()._handler_class()
        post_started = self.post_started

        class ObservableHandler(handler):
            def do_POST(self) -> None:  # noqa: N802
                post_started.set()
                super().do_POST()

        return ObservableHandler


class _RunningServer:
    def __init__(
        self,
        token: str,
        heartbeat: float,
        executor: _FakeExecutor | None = None,
        control_owner: str = "agent",
    ) -> None:
        self.runtime = _FakeRuntime(control_owner=control_owner)
        self.executor = executor or _FakeExecutor()
        self.server = _ObservableGatewayApiServer(
            self.runtime,  # type: ignore[arg-type]
            self.executor,  # type: ignore[arg-type]
            host="127.0.0.1",
            port=0,
            bearer_token=token,
            sse_heartbeat_seconds=heartbeat,
            sse_queue_size=2,
        )

    def __enter__(self) -> tuple[GatewayApiServer, _FakeRuntime]:
        self.server.start()
        return self.server, self.runtime

    def __exit__(self, *_args: object) -> None:
        self.server.stop()


def _running_server(
    token: str = "", heartbeat: float = 0.1, control_owner: str = "agent"
) -> _RunningServer:
    return _RunningServer(token, heartbeat, control_owner=control_owner)


def _json_request(
    server: GatewayApiServer,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    host, port = server.address
    connection = http.client.HTTPConnection(host, port, timeout=2)
    request_headers = dict(headers or {})
    encoded: bytes | None = None
    if body is not None:
        encoded = json.dumps(body).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    try:
        connection.request(method, path, body=encoded, headers=request_headers)
        response = connection.getresponse()
        payload = json.loads(response.read().decode("utf-8"))
        return response.status, payload
    finally:
        connection.close()


def _open_events(
    server: GatewayApiServer, token: str = ""
) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
    host, port = server.address
    connection = http.client.HTTPConnection(host, port, timeout=2)
    headers = {"Accept": "text/event-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    connection.request("GET", "/v1/devices/room_node_01/events", headers=headers)
    response = connection.getresponse()
    if response.status != 200:
        body = response.read().decode("utf-8")
        connection.close()
        raise AssertionError(f"SSE status={response.status}, body={body}")
    return connection, response


def _read_sse_event(response: http.client.HTTPResponse) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    while True:
        raw = response.readline()
        if not raw:
            raise AssertionError("SSE connection closed before a DeviceEvent arrived")
        line = raw.decode("utf-8").rstrip("\r\n")
        if line.startswith(":"):
            continue
        if not line:
            if fields:
                return fields
            continue
        name, separator, value = line.partition(":")
        if not separator:
            continue
        value = value.lstrip(" ")
        fields[name] = json.loads(value) if name == "data" else value


def _state(seq: int) -> dict[str, Any]:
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


def _event(seq: int) -> dict[str, Any]:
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


def _command(request_id: str) -> dict[str, Any]:
    return {
        "schema_version": "0.1-rc1",
        "type": "command",
        "request_id": request_id,
        "device_id": "room_node_01",
        "command": "set_light",
        "args": {"power": "ON"},
    }
