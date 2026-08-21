from __future__ import annotations

import json
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote, urlparse

from .command import CommandExecutor
from .runtime import GatewayRuntime


class GatewayApiServer:
    def __init__(
        self,
        runtime: GatewayRuntime,
        executor: CommandExecutor,
        host: str = "127.0.0.1",
        port: int = 8787,
        bearer_token: str = "",
    ) -> None:
        self.runtime = runtime
        self.executor = executor
        self.bearer_token = bearer_token
        handler = self._handler_class()
        self._server = ThreadingHTTPServer((host, port), handler)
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

        class Handler(BaseHTTPRequestHandler):
            server_version = "JBGGateway/0.1"

            def do_GET(self) -> None:  # noqa: N802
                if not self._authorized(token):
                    return
                path = urlparse(self.path).path
                if path == "/health":
                    self._json(HTTPStatus.OK, {"ok": True, "gateway": runtime.public_status()})
                    return
                prefix = "/v1/devices/"
                suffix = "/state"
                if path.startswith(prefix) and path.endswith(suffix):
                    logical_id = unquote(path[len(prefix) : -len(suffix)]).strip("/")
                    if logical_id != runtime.config.logical_device_id:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "unknown device"})
                        return
                    snapshot = runtime.state.snapshot()
                    if snapshot is None:
                        self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "state unavailable"})
                        return
                    self._json(HTTPStatus.OK, snapshot)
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
                    self._json(HTTPStatus.OK, executor.execute(body))
                except (ValueError, json.JSONDecodeError) as exc:
                    self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

            def log_message(self, _format: str, *_args: Any) -> None:
                return

            def _authorized(self, expected: str) -> bool:
                if not expected:
                    return True
                if self.headers.get("Authorization", "") == f"Bearer {expected}":
                    return True
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return False

            def _json(self, status: HTTPStatus, body: dict[str, Any]) -> None:
                payload = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                self.send_response(int(status))
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        return Handler
