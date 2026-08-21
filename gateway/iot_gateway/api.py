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
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="gateway-http", daemon=True
        )
        self._thread.start()
        self._started = True

    def stop(self) -> None:
        self._stopping.set()
        if self._started:
            self._server.shutdown()
        self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._started = False

    def _handler_class(self) -> type[BaseHTTPRequestHandler]:
        runtime = self.runtime
        executor = self.executor
        token = self.bearer_token
        stopping = self._stopping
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
                    if logical_id != runtime.config.logical_device_id:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "unknown device"})
                        return
                    snapshot = runtime.state.snapshot()
                    if snapshot is None:
                        self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "state unavailable"})
                        return
                    try:
                        snapshot = runtime.codec.validate_device_snapshot(snapshot)
                    except ContractError:
                        self._json(
                            HTTPStatus.INTERNAL_SERVER_ERROR,
                            {"error": "gateway snapshot violates Device Contract"},
                        )
                        return
                    self._json(HTTPStatus.OK, snapshot)
                    return

                logical_id = self._device_id(path, "/events")
                if logical_id is not None:
                    if logical_id != runtime.config.logical_device_id:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "unknown device"})
                        return
                    accept = self.headers.get("Accept", "")
                    if "text/event-stream" not in accept.lower():
                        self._json(
                            HTTPStatus.NOT_ACCEPTABLE,
                            {"error": "Accept: text/event-stream is required"},
                        )
                        return
                    self._events(runtime, stopping, heartbeat_seconds, client_queue_size)
                    return

                self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                if not self._authorized(token):
                    return
                if urlparse(self.path).path != "/v1/commands":
                    self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    body = json.loads(self.rfile.read(length).decode("utf-8"))
                    if not isinstance(body, dict):
                        raise ValueError("request body must be an object")
                    command = runtime.codec.validate_command(body)
                    snapshot = runtime.state.snapshot()
                    availability = (
                        str(snapshot["gateway"]["availability"])
                        if snapshot is not None
                        else "OFFLINE"
                    )
                    result = executor.execute(command, availability=availability)
                except (ValueError, json.JSONDecodeError, ContractError) as exc:
                    self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                try:
                    result = runtime.codec.validate_tool_execution_result(result)
                except ContractError:
                    self._json(
                        HTTPStatus.INTERNAL_SERVER_ERROR,
                        {"error": "command result violates Device Contract"},
                    )
                    return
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
                stop_event: threading.Event,
                heartbeat: float,
                queue_size: int,
            ) -> None:
                # One bounded queue per client isolates MQTT ingestion from slow
                # or disconnected HTTP peers. This callback never touches wfile.
                events: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=queue_size)

                def enqueue_event(event: dict[str, Any]) -> None:
                    try:
                        validated = current_runtime.codec.validate_device_event(event)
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

                unsubscribe = current_runtime.state.subscribe_events(enqueue_event)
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

            def _json(self, status: HTTPStatus, body: dict[str, Any]) -> None:
                payload = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode(
                    "utf-8"
                )
                self.send_response(int(status))
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        return Handler


def _sse_field(value: str) -> str:
    return value.replace("\r", "").replace("\n", "")
