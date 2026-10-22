"""Offline subprocess fixture: production Gateway API + real SQLite CAS.

Device behavior remains software-only. No cloud client, network upstream, serial
port, firmware, or physical device is opened. Use a temporary/ignored database.
The fixed TOKEN is a public test sentinel, never a production credential.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import threading
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlparse


REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "gateway"))

from fixture_gateway import DEVICE_ID, TOKEN, Handler as DeviceFixture  # noqa: E402
from iot_gateway.api import GatewayApiServer  # noqa: E402
from iot_gateway.contract import ContractCodec  # noqa: E402
from iot_gateway.service_records import ServiceRecordStore  # noqa: E402


class _FixtureDatabase:
    """Test-only device state/counters survive optional Gateway restarts too."""

    def __init__(self, path: Path) -> None:
        self.path = path
        with closing(self.connect()) as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS fixture_device_state (
                    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                    mode TEXT NOT NULL, power TEXT NOT NULL, seq INTEGER NOT NULL,
                    command_post_count INTEGER NOT NULL,
                    command_execution_count INTEGER NOT NULL
                );
                INSERT OR IGNORE INTO fixture_device_state VALUES (1, 'AUTO', 'OFF', 7, 0, 0);
                CREATE TABLE IF NOT EXISTS fixture_command_ledger (
                    request_id TEXT PRIMARY KEY,
                    fingerprint TEXT NOT NULL,
                    result TEXT NOT NULL
                );
            """)

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.execute("PRAGMA synchronous = FULL")
        return connection

    def snapshot(self) -> dict[str, Any]:
        # Reuse the existing fixture's contract shape, then apply persistent
        # test state. The original fixture module is not started or modified.
        result = DeviceFixture._snapshot()
        with closing(self.connect()) as connection:
            mode, power, seq = connection.execute(
                "SELECT mode, power, seq FROM fixture_device_state WHERE singleton = 1"
            ).fetchone()
        result["device"]["control_mode"] = mode
        result["device"]["actuators"]["light"]["reported"]["power"] = power
        result["device"]["seq"] = seq
        result["device"]["uptime_ms"] = seq * 100
        return result

    def record_post(self) -> None:
        with closing(self.connect()) as connection:
            with connection:
                connection.execute(
                    "UPDATE fixture_device_state SET command_post_count = command_post_count + 1 "
                    "WHERE singleton = 1"
                )

    def stats(self) -> dict[str, Any]:
        with closing(self.connect()) as connection:
            mode, power, seq, posts, executions = connection.execute(
                "SELECT mode, power, seq, command_post_count, command_execution_count "
                "FROM fixture_device_state WHERE singleton = 1"
            ).fetchone()
        return {
            "fixture": True,
            "evidence_level": "E1",
            "command_post_count": posts,
            "command_execution_count": executions,
            "control_mode": mode,
            "power": power,
            "seq": seq,
        }

    def execute(self, command: dict[str, Any], availability: str | None = None) -> dict[str, Any]:
        request_id = command["request_id"]
        if availability in ("STALE", "OFFLINE"):
            code = "STALE_STATE" if availability == "STALE" else "DEVICE_OFFLINE"
            return DeviceFixture._failed(request_id, code, "fixture unavailable")
        fingerprint = json.dumps(
            {key: command[key] for key in ("device_id", "command", "args")},
            sort_keys=True, separators=(",", ":"),
        )
        with closing(self.connect()) as connection:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                previous = connection.execute(
                    "SELECT fingerprint, result FROM fixture_command_ledger WHERE request_id = ?",
                    (request_id,),
                ).fetchone()
                if previous is not None:
                    if previous[0] == fingerprint:
                        return json.loads(previous[1])
                    return DeviceFixture._failed(request_id, "REQUEST_ID_CONFLICT", "request_id conflict")
                mode, power = connection.execute(
                    "SELECT mode, power FROM fixture_device_state WHERE singleton = 1"
                ).fetchone()
                name = command["command"]
                args = command["args"]
                if command["device_id"] != DEVICE_ID:
                    result = DeviceFixture._failed(request_id, "UNKNOWN_DEVICE", "unknown device")
                elif name == "set_control_mode" and args.get("mode") in ("AUTO", "REMOTE"):
                    mode = args["mode"]
                    result = {"request_id": request_id, "status": "SUCCESS",
                              "result": {"reported": {"control_mode": mode}}}
                elif name == "set_light" and mode != "REMOTE":
                    result = DeviceFixture._failed(request_id, "MODE_CONFLICT", "control mode is AUTO")
                elif name == "set_light" and args.get("power") in ("ON", "OFF"):
                    power = args["power"]
                    result = {"request_id": request_id, "status": "SUCCESS",
                              "result": {"reported": {"light": {"power": power}}}}
                else:
                    result = DeviceFixture._failed(request_id, "INVALID_ARGUMENT", "invalid command")
                connection.execute(
                    "UPDATE fixture_device_state SET mode = ?, power = ?, seq = seq + 1, "
                    "command_execution_count = command_execution_count + 1 WHERE singleton = 1",
                    (mode, power),
                )
                connection.execute(
                    "INSERT INTO fixture_command_ledger VALUES (?, ?, ?)",
                    (request_id, fingerprint, json.dumps(result, separators=(",", ":"))),
                )
                return result


class _FixtureRuntime:
    control_owner = "agent"

    def __init__(self, database: _FixtureDatabase) -> None:
        self.database = database
        self.config = SimpleNamespace(logical_device_id=DEVICE_ID, control_owner="agent")
        self.codec = ContractCodec(REPO_ROOT / "book" / "contracts" / "device-contract.schema.json")
        self.state = SimpleNamespace(
            snapshot=database.snapshot,
            subscribe_events=lambda _callback: (lambda: None),
        )

    def public_status(self) -> dict[str, Any]:
        return {"control_owner": self.control_owner, "fixture": True, "evidence_level": "E1"}


class _FixtureApiServer(GatewayApiServer):
    def __init__(self, database: _FixtureDatabase, port: int) -> None:
        self.fixture_database = database
        super().__init__(
            _FixtureRuntime(database),  # type: ignore[arg-type]
            database,  # type: ignore[arg-type]
            host="127.0.0.1", port=port, bearer_token=TOKEN,
            service_record_store=ServiceRecordStore(database.path),
        )

    def _handler_class(self):
        parent = super()._handler_class()
        database = self.fixture_database

        class Handler(parent):
            def do_GET(self) -> None:
                if urlparse(self.path).path == "/__test/stats":
                    self._json(200, database.stats())
                    return
                super().do_GET()

            def do_POST(self) -> None:
                if urlparse(self.path).path == "/v1/commands":
                    database.record_post()
                super().do_POST()

        return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    parser.add_argument("--ready-file", required=True)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--stop-file")
    args = parser.parse_args()
    path = Path(args.database).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    server = _FixtureApiServer(_FixtureDatabase(path), args.port)
    ready = Path(args.ready_file)
    ready.parent.mkdir(parents=True, exist_ok=True)
    stop = Path(args.stop_file) if args.stop_file else None
    try:
        server.start()
        pending_ready = ready.with_suffix(ready.suffix + ".tmp")
        pending_ready.write_text(json.dumps({
            "base_url": f"http://127.0.0.1:{server.address[1]}",
            "gateway_port": server.address[1],
            "fixture": True,
            "evidence_level": "E1",
        }), encoding="ascii")
        pending_ready.replace(ready)
        wait = threading.Event()
        while stop is None or not stop.exists():
            wait.wait(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
