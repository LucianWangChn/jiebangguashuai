from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


TOKEN = "fixture-sentinel-token"
DEVICE_ID = "room_node_01"
REDIRECT_DEVICE_ID = "redirect_node"
NONSTANDARD_2XX_ID = "fixture-http-202"
PROXY_PORT = 0
PROXY_CAPTURE_FILE: Path | None = None
PROXY_CAPTURE_LOCK = threading.Lock()

EVENT = {
    "schema_version": "0.1-rc1",
    "type": "event",
    "device_id": DEVICE_ID,
    "boot_id": "boot-http-fixture",
    "seq": 8,
    "uptime_ms": 800,
    "name": "motion_changed",
    "data": {"from": False, "to": True},
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    state_lock = threading.Lock()
    mode = "AUTO"
    power = "OFF"
    seq = 7
    state_failure_countdown = 0
    health_mode = "agent"
    command_post_count = 0
    ledger: dict[str, tuple[str, dict[str, object]]] = {}

    def do_GET(self) -> None:
        if self.path.startswith("/__test/fail-state-after/"):
            try:
                countdown = int(self.path.rsplit("/", 1)[1])
                if countdown < 1:
                    raise ValueError
            except ValueError:
                self._json(400, {"error": "invalid countdown"})
                return
            with self.state_lock:
                type(self).state_failure_countdown = countdown
            self._json(200, {"state_failure_countdown": countdown})
            return

        if self.path.startswith("/__test/health-mode/"):
            mode = self.path.rsplit("/", 1)[1]
            if mode not in {"agent", "presence_policy", "missing", "invalid", "http_503"}:
                self._json(400, {"error": "invalid health mode"})
                return
            with self.state_lock:
                type(self).health_mode = mode
            self._json(200, {"health_mode": mode})
            return

        if self.path == "/__test/stats":
            with self.state_lock:
                command_post_count = type(self).command_post_count
            self._json(200, {"command_post_count": command_post_count})
            return

        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self._json(401, {"error": "unauthorized"})
            return

        if self.path == "/health":
            with self.state_lock:
                health_mode = type(self).health_mode
            if health_mode == "http_503":
                self._json(503, {"error": "simulated health failure"})
            elif health_mode == "missing":
                self._json(200, {"ok": True, "gateway": {}})
            elif health_mode == "invalid":
                self._json(200, {"ok": True, "gateway": {"control_owner": 17}})
            else:
                self._json(200, {"ok": True, "gateway": {"control_owner": health_mode}})
            return

        if self.path == f"/v1/devices/{REDIRECT_DEVICE_ID}/state":
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{PROXY_PORT}/redirect-capture")
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            return

        if self.path == f"/v1/devices/{DEVICE_ID}/state":
            if self._consume_state_failure():
                self._json(503, {"error": "simulated final state readback failure"})
                return
            self._json(200, self._snapshot())
            return

        if self.path == f"/v1/devices/{DEVICE_ID}/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            event_json = json.dumps(EVENT, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            fragments = [
                b": heart",
                b"beat\n\n",
                b"id: boot-http-fixture:8\nevent: motion_",
                b"changed\ndata: ",
                event_json[:37],
                event_json[37:],
                b"\n\n",
            ]
            try:
                for fragment in fragments:
                    self.wfile.write(fragment)
                    self.wfile.flush()
                    time.sleep(0.01)
            except (BrokenPipeError, ConnectionResetError):
                pass
            self.close_connection = True
            return

        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        with self.state_lock:
            type(self).command_post_count += 1
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self._json(401, {"error": "unauthorized"})
            return
        if self.path != "/v1/commands":
            self._json(404, {"error": "not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            command = json.loads(self.rfile.read(length).decode("utf-8"))
            request_id = str(command["request_id"])
            device_id = str(command["device_id"])
            command_name = str(command["command"])
            args = command["args"]
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            self._json(400, {"error": "invalid command"})
            return

        if device_id != DEVICE_ID:
            self._json(200, self._failed(request_id, "UNKNOWN_DEVICE", "unknown device"))
            return

        fingerprint = json.dumps(
            {"command": command_name, "args": args}, sort_keys=True, separators=(",", ":")
        )
        with self.state_lock:
            previous = self.ledger.get(request_id)
            if previous is not None:
                previous_fingerprint, previous_result = previous
                if previous_fingerprint == fingerprint:
                    self._json(200, previous_result)
                else:
                    self._json(
                        200,
                        self._failed(request_id, "REQUEST_ID_CONFLICT", "request_id conflict"),
                    )
                return

            if command_name == "set_control_mode":
                mode = str(args.get("mode", ""))
                if mode not in {"AUTO", "REMOTE"}:
                    result = self._failed(request_id, "INVALID_ARGUMENT", "invalid mode")
                else:
                    type(self).mode = mode
                    type(self).seq += 1
                    result = {
                        "request_id": request_id,
                        "status": "SUCCESS",
                        "result": {"reported": {"control_mode": mode}},
                    }
            elif command_name == "set_light":
                power = str(args.get("power", ""))
                if type(self).mode != "REMOTE":
                    result = self._failed(request_id, "MODE_CONFLICT", "control mode is AUTO")
                elif power not in {"ON", "OFF"}:
                    result = self._failed(request_id, "INVALID_ARGUMENT", "invalid power")
                else:
                    type(self).power = power
                    type(self).seq += 1
                    result = {
                        "request_id": request_id,
                        "status": "SUCCESS",
                        "result": {"reported": {"light": {"power": power}}},
                    }
            else:
                result = self._failed(request_id, "UNSUPPORTED_COMMAND", "unsupported command")

            self.ledger[request_id] = (fingerprint, result)
            response_status = 202 if request_id == NONSTANDARD_2XX_ID else 200
            self._json(response_status, result)

    @classmethod
    def _consume_state_failure(cls) -> bool:
        with cls.state_lock:
            if cls.state_failure_countdown <= 0:
                return False
            cls.state_failure_countdown -= 1
            return cls.state_failure_countdown == 0

    @classmethod
    def _snapshot(cls) -> dict[str, object]:
        with cls.state_lock:
            return {
                "device": {
                    "schema_version": "0.1-rc1",
                    "type": "state",
                    "device_id": DEVICE_ID,
                    "boot_id": "boot-http-fixture",
                    "seq": cls.seq,
                    "uptime_ms": cls.seq * 100,
                    "sensors": {"motion_detected": False, "is_bright": True},
                    "actuators": {"light": {"reported": {"power": cls.power}}},
                    "control_mode": cls.mode,
                },
                "gateway": {"availability": "ONLINE", "last_state_age_ms": 10},
            }

    @staticmethod
    def _failed(request_id: str, code: str, message: str) -> dict[str, object]:
        return {
            "request_id": request_id,
            "status": "FAILED",
            "error": {"code": code, "message": message},
        }

    def _json(self, status: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def log_message(self, format: str, *args: object) -> None:
        return


class ProxyCaptureHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        self._capture()

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        if length > 0:
            self.rfile.read(length)
        self._capture()

    def _capture(self) -> None:
        if PROXY_CAPTURE_FILE is not None:
            authorization_present = self.headers.get("Authorization") is not None
            with PROXY_CAPTURE_LOCK:
                PROXY_CAPTURE_FILE.write_text(
                    f"request_received=true\nauthorization_present={authorization_present}\n",
                    encoding="ascii",
                )
        body = b"proxy must not receive localhost traffic"
        self.send_response(502)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def log_message(self, format: str, *args: object) -> None:
        return


def main() -> int:
    global PROXY_CAPTURE_FILE, PROXY_PORT

    parser = argparse.ArgumentParser()
    parser.add_argument("--ready-file", required=True)
    parser.add_argument("--proxy-capture-file", required=True)
    args = parser.parse_args()

    PROXY_CAPTURE_FILE = Path(args.proxy_capture_file)
    proxy_server = ThreadingHTTPServer(("127.0.0.1", 0), ProxyCaptureHandler)
    proxy_server.daemon_threads = True
    PROXY_PORT = proxy_server.server_port
    proxy_thread = threading.Thread(target=proxy_server.serve_forever, kwargs={"poll_interval": 0.1})
    proxy_thread.daemon = True
    proxy_thread.start()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    Path(args.ready_file).write_text(
        json.dumps({"gateway_port": server.server_port, "proxy_port": PROXY_PORT}),
        encoding="ascii",
    )
    try:
        server.serve_forever(poll_interval=0.1)
    finally:
        proxy_server.shutdown()
        proxy_server.server_close()
        proxy_thread.join(timeout=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
