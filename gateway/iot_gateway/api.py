from __future__ import annotations

import hmac
import json
import queue
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote, urlparse

from .command import CommandExecutor
from .contract import ContractError
from .runtime import GatewayRuntime


class GatewayApiServer:
    def __init__(
        self,
        runtime: GatewayRuntime,
        executor: CommandExecutor,
        host: str = "127.0.0.1",
        port: int = 8787,
        bearer_token: str = "",
        sse_heartbeat_seconds: float = 15.0,
        sse_queue_size: int = 64,
    ) -> None:
        if sse_heartbeat_seconds <= 0:
            raise ValueError("sse_heartbeat_seconds must be positive")
        if sse_queue_size <= 0:
            raise ValueError("sse_queue_size must be positive")
        self.runtime = runtime
        self.executor = executor
        self.bearer_token = bearer_token
        self.sse_heartbeat_seconds = sse_heartbeat_seconds
        self.sse_queue_size = sse_queue_size
        self._stopping = threading.Event()
        self._command_admission = _CommandAdmissionGate()
        self._stop_lock = threading.Lock()
        self._closed = False
        handler = self._handler_class()
        self._server = ThreadingHTTPServer((host, port), handler)
        # An SSE request owns a long-lived request thread. It must not prevent
        # shutdown if the peer disappears without a clean TCP close.
        self._server.daemon_threads = True
        self._thread: threading.Thread | None = None
        self._started = False

    @property
    def address(self) -> tuple[str, int]:
        host, port = self._server.server_address[:2]
        return str(host), int(port)

    def start(self) -> None:
        if self._closed:
            raise RuntimeError("gateway API server is already closed")
        if self._started:
            return
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="gateway-http", daemon=True
        )
        self._thread.start()
        self._started = True

    def stop(self) -> None:
        # Fence commands before touching the listening socket. A request that
        # is still uploading its body can finish parsing, but it cannot enter
        # the executor after this point. Commands admitted before the fence are
        # drained before stop returns, so runtime shutdown cannot race them.
        self._command_admission.close()
        self._stopping.set()
        cleanup_errors: list[str] = []
        try:
            with self._stop_lock:
                if not self._closed:
                    if self._started:
                        try:
                            self._server.shutdown()
                        except BaseException as exc:
                            cleanup_errors.append(
                                f"server shutdown failed: {type(exc).__name__}: {exc}"
                            )
                    try:
                        self._server.server_close()
                    except BaseException as exc:
                        cleanup_errors.append(
                            f"server close failed: {type(exc).__name__}: {exc}"
                        )
                    if self._thread is not None:
                        try:
                            self._thread.join(timeout=3)
                            if self._thread.is_alive():
                                cleanup_errors.append(
                                    "HTTP server thread did not stop within 3 seconds"
                                )
                        except BaseException as exc:
                            cleanup_errors.append(
                                f"server thread join failed: {type(exc).__name__}: {exc}"
                            )
                    self._started = False
                    self._closed = True
        finally:
            # Socket cleanup errors must never let runtime shutdown overtake a
            # command that already crossed the admission fence.
            self._command_admission.drain()
        if cleanup_errors:
            raise RuntimeError("gateway API stop incomplete: " + "; ".join(cleanup_errors))

    @property
    def accepting_commands(self) -> bool:
        return self._command_admission.accepting

    def _handler_class(self) -> type[BaseHTTPRequestHandler]:
        runtime = self.runtime
        executor = self.executor
        token = self.bearer_token
        stopping = self._stopping
        command_admission = self._command_admission
        heartbeat_seconds = self.sse_heartbeat_seconds
        client_queue_size = self.sse_queue_size

        class Handler(BaseHTTPRequestHandler):
            server_version = "JBGGateway/0.1"
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802
                if not self._authorized(token):
                    return
                path = urlparse(self.path).path
                if path == "/health":
                    self._json(HTTPStatus.OK, {"ok": True, "gateway": runtime.public_status()})
                    return

                logical_id = self._device_id(path, "/state")
                if logical_id is not None:
                    if _runtime_route(runtime, logical_id) is None:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "unknown device"})
                        return
                    snapshot = _runtime_snapshot(runtime, logical_id)
                    if snapshot is None:
                        self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "state unavailable"})
                        return
                    try:
                        snapshot = _runtime_validate_snapshot(
                            runtime, logical_id, snapshot
                        )
                    except ContractError:
                        self._json(
                            HTTPStatus.INTERNAL_SERVER_ERROR,
                            {"error": "gateway snapshot violates configured device contract"},
                        )
                        return
                    self._json(HTTPStatus.OK, snapshot)
                    return

                logical_id = self._device_id(path, "/events")
                if logical_id is not None:
                    if _runtime_route(runtime, logical_id) is None:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "unknown device"})
                        return
                    accept = self.headers.get("Accept", "")
                    if "text/event-stream" not in accept.lower():
                        self._json(
                            HTTPStatus.NOT_ACCEPTABLE,
                            {"error": "Accept: text/event-stream is required"},
                        )
                        return
                    self._events(
                        runtime,
                        logical_id,
                        stopping,
                        heartbeat_seconds,
                        client_queue_size,
                    )
                    return

                self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                if not self._authorized(token):
                    return
                if urlparse(self.path).path != "/v1/commands":
                    self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                    return
                # Client-side /health admission is only an early diagnostic.
                # Enforce ownership again at the mutation boundary so a stale
                # preflight or another localhost client cannot bypass it. Reject
                # before reading the body or incrementing the admission gate.
                if runtime.control_owner != "agent":
                    self._json(
                        HTTPStatus.CONFLICT,
                        {
                            "error": (
                                f"gateway command control is owned by "
                                f"{runtime.control_owner}; command was not executed"
                            ),
                            "control_owner": runtime.control_owner,
                        },
                        close_connection=True,
                    )
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    body = json.loads(self.rfile.read(length).decode("utf-8"))
                    if not isinstance(body, dict):
                        raise ValueError("request body must be an object")
                    _route, command = _runtime_validate_command(runtime, body)
                except (ValueError, json.JSONDecodeError, ContractError) as exc:
                    self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                if not command_admission.try_enter():
                    self._json(
                        HTTPStatus.SERVICE_UNAVAILABLE,
                        {"error": "gateway is stopping; command was not executed"},
                    )
                    return
                try:
                    logical_device_id = str(command["device_id"])
                    snapshot = _runtime_snapshot(runtime, logical_device_id)
                    availability = (
                        str(snapshot["gateway"]["availability"])
                        if snapshot is not None
                        else "OFFLINE"
                    )
                    result = executor.execute(command, availability=availability)
                    try:
                        result = _runtime_validate_tool_result(
                            runtime,
                            logical_device_id, result
                        )
                    except ContractError:
                        self._json(
                            HTTPStatus.INTERNAL_SERVER_ERROR,
                            {"error": "command result violates Device Contract"},
                        )
                        return
                finally:
                    command_admission.leave()
                self._json(HTTPStatus.OK, result)

            def log_message(self, _format: str, *_args: Any) -> None:
                return

            def _authorized(self, expected: str) -> bool:
                if not expected:
                    return True
                actual = self.headers.get("Authorization", "")
                if hmac.compare_digest(actual, f"Bearer {expected}"):
                    return True
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return False

            def _device_id(self, path: str, suffix: str) -> str | None:
                prefix = "/v1/devices/"
                if not path.startswith(prefix) or not path.endswith(suffix):
                    return None
                encoded = path[len(prefix) : -len(suffix)].strip("/")
                return unquote(encoded)

            def _events(
                self,
                current_runtime: GatewayRuntime,
                logical_device_id: str,
                stop_event: threading.Event,
                heartbeat: float,
                queue_size: int,
            ) -> None:
                # One bounded queue per client isolates MQTT ingestion from slow
                # or disconnected HTTP peers. This callback never touches wfile.
                events: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=queue_size)

                def enqueue_event(event: dict[str, Any]) -> None:
                    try:
                        validated = _runtime_validate_event(
                            current_runtime,
                            logical_device_id, event
                        )
                    except ContractError:
                        # Production events have already passed the same frozen
                        # schema in ContractCodec.parse_contract_message().
                        return
                    try:
                        events.put_nowait(validated)
                        return
                    except queue.Full:
                        pass
                    # Keep the newest bounded window. Both operations are
                    # non-blocking, so an MQTT callback cannot wait on this peer.
                    try:
                        events.get_nowait()
                    except queue.Empty:
                        pass
                    try:
                        events.put_nowait(validated)
                    except queue.Full:
                        pass

                unsubscribe = _runtime_subscribe_events(
                    current_runtime,
                    logical_device_id, enqueue_event
                )
                try:
                    self.send_response(int(HTTPStatus.OK))
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "keep-alive")
                    self.send_header("X-Accel-Buffering", "no")
                    self.end_headers()
                    self.wfile.flush()

                    while not stop_event.is_set():
                        try:
                            event = events.get(timeout=heartbeat)
                        except queue.Empty:
                            self.wfile.write(b": heartbeat\n\n")
                            self.wfile.flush()
                            continue
                        event_id = _sse_field(f"{event['boot_id']}:{event['seq']}")
                        event_name = _sse_field(str(event["name"]))
                        data = json.dumps(
                            event, ensure_ascii=False, separators=(",", ":")
                        )
                        payload = (
                            f"id: {event_id}\n"
                            f"event: {event_name}\n"
                            f"data: {data}\n\n"
                        ).encode("utf-8")
                        self.wfile.write(payload)
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                    return
                finally:
                    # Safe even if sending headers failed or the peer resets more
                    # than once; StateStore's unsubscribe is explicitly idempotent.
                    unsubscribe()
                    self.close_connection = True

            def _json(
                self,
                status: HTTPStatus,
                body: dict[str, Any],
                close_connection: bool = False,
            ) -> None:
                payload = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode(
                    "utf-8"
                )
                if close_connection:
                    self.close_connection = True
                self.send_response(int(status))
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                if close_connection:
                    self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(payload)

        return Handler


def _runtime_route(runtime: GatewayRuntime, logical_device_id: str) -> Any | None:
    resolver = getattr(runtime, "route_for_device", None)
    if callable(resolver):
        return resolver(logical_device_id)
    if logical_device_id == runtime.config.logical_device_id:
        return runtime.config
    return None


def _runtime_snapshot(
    runtime: GatewayRuntime, logical_device_id: str
) -> dict[str, Any] | None:
    resolver = getattr(runtime, "snapshot", None)
    if callable(resolver):
        return resolver(logical_device_id)
    if logical_device_id != runtime.config.logical_device_id:
        return None
    return runtime.state.snapshot()


def _runtime_validate_snapshot(
    runtime: GatewayRuntime, logical_device_id: str, payload: dict[str, Any]
) -> dict[str, Any]:
    validator = getattr(runtime, "validate_device_snapshot", None)
    if callable(validator):
        return validator(logical_device_id, payload)
    return runtime.codec.validate_device_snapshot(payload)


def _runtime_validate_event(
    runtime: GatewayRuntime, logical_device_id: str, payload: dict[str, Any]
) -> dict[str, Any]:
    validator = getattr(runtime, "validate_device_event", None)
    if callable(validator):
        return validator(logical_device_id, payload)
    return runtime.codec.validate_device_event(payload)


def _runtime_validate_command(
    runtime: GatewayRuntime, payload: dict[str, Any]
) -> tuple[Any, dict[str, Any]]:
    validator = getattr(runtime, "validate_command", None)
    if callable(validator):
        return validator(payload)
    return runtime.config, runtime.codec.validate_command(payload)


def _runtime_validate_tool_result(
    runtime: GatewayRuntime, logical_device_id: str, payload: dict[str, Any]
) -> dict[str, Any]:
    validator = getattr(runtime, "validate_tool_execution_result", None)
    if callable(validator):
        return validator(logical_device_id, payload)
    return runtime.codec.validate_tool_execution_result(payload)


def _runtime_subscribe_events(
    runtime: GatewayRuntime,
    logical_device_id: str,
    callback: Any,
) -> Any:
    subscribe = getattr(runtime, "subscribe_events", None)
    if callable(subscribe):
        return subscribe(logical_device_id, callback)
    return runtime.state.subscribe_events(callback)


class _CommandAdmissionGate:
    """Atomic command fence with an unbounded drain for admitted work."""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._accepting = True
        self._active = 0

    @property
    def accepting(self) -> bool:
        with self._condition:
            return self._accepting

    def try_enter(self) -> bool:
        with self._condition:
            if not self._accepting:
                return False
            self._active += 1
            return True

    def leave(self) -> None:
        with self._condition:
            if self._active <= 0:
                raise RuntimeError("command admission counter underflow")
            self._active -= 1
            if self._active == 0:
                self._condition.notify_all()

    def close(self) -> None:
        with self._condition:
            self._accepting = False

    def drain(self) -> None:
        with self._condition:
            while self._active:
                self._condition.wait()


def _sse_field(value: str) -> str:
    return value.replace("\r", "").replace("\n", "")
