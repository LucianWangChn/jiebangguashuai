"""Opaque Agent records: SQLite CAS, append-only receipts, no business execution."""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any


MAX_REQUEST_BYTES = 2 * 1024 * 1024
MAX_SNAPSHOT_BYTES = 64 * 1024
MAX_RECEIPT_BYTES = 8 * 1024
MAX_BATCH_ITEMS = 64
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@/-]{0,127}\Z")


class ServiceRecordError(ValueError):
    code = "SERVICE_RECORD_INVALID"


class ServiceRecordNotFound(ServiceRecordError):
    code = "SERVICE_RECORD_NOT_FOUND"


class ServiceRecordConflict(ServiceRecordError):
    code = "SERVICE_RECORD_CONFLICT"


class ServiceRecordStore:
    """One connection per operation; one transaction for snapshot and receipts.

    The authenticated internal Agent asserts principal ownership. This store does
    not authenticate end users, evaluate authorizations, or execute actions.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = self._connect()
        try:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS service_records (
                    service_id TEXT PRIMARY KEY,
                    principal TEXT NOT NULL,
                    version INTEGER NOT NULL CHECK(version > 0),
                    snapshot TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS service_events (
                    service_id TEXT NOT NULL REFERENCES service_records(service_id),
                    event_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    PRIMARY KEY(service_id, event_id)
                );
                CREATE TABLE IF NOT EXISTS service_actions (
                    service_id TEXT NOT NULL REFERENCES service_records(service_id),
                    action_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    PRIMARY KEY(service_id, action_id)
                );
                """
            )
        finally:
            connection.close()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5.0)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA synchronous = FULL")
        return connection

    def get(self, service_id: str, principal: str) -> dict[str, Any]:
        _identifier(service_id, "service_id")
        _identifier(principal, "principal")
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT version, snapshot FROM service_records "
                "WHERE service_id = ? AND principal = ?",
                (service_id, principal),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            raise ServiceRecordNotFound("service record not found")
        return _record(service_id, principal, row[0], row[1])

    def commit(self, body: dict[str, Any]) -> dict[str, Any]:
        required = {
            "service_id", "principal", "expected_version", "snapshot", "events", "actions"
        }
        if not isinstance(body, dict) or set(body) != required:
            raise ServiceRecordError("request fields must match the service-record contract")
        service_id = _identifier(body["service_id"], "service_id")
        principal = _identifier(body["principal"], "principal")
        expected = body["expected_version"]
        if type(expected) is not int or not 0 <= expected < 2**63 - 1:
            raise ServiceRecordError("expected_version must be a non-negative 64-bit integer")
        snapshot = _object_json(body["snapshot"], "snapshot", MAX_SNAPSHOT_BYTES)
        events = _receipts(body["events"], "events", "event_id")
        actions = _receipts(body["actions"], "actions", "action_id")
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            current = connection.execute(
                "SELECT principal, version FROM service_records WHERE service_id = ?",
                (service_id,),
            ).fetchone()
            if current is not None and current[0] != principal:
                raise ServiceRecordNotFound("service record not found")
            if (current is None and expected != 0) or (
                current is not None and current[1] != expected
            ):
                raise ServiceRecordConflict("service record version conflict")
            version = expected + 1
            if current is None:
                connection.execute(
                    "INSERT INTO service_records VALUES (?, ?, ?, ?)",
                    (service_id, principal, version, snapshot),
                )
            else:
                connection.execute(
                    "UPDATE service_records SET version = ?, snapshot = ? "
                    "WHERE service_id = ? AND principal = ? AND version = ?",
                    (version, snapshot, service_id, principal, expected),
                )
            for receipt_id, payload in events:
                connection.execute(
                    "INSERT INTO service_events VALUES (?, ?, ?, ?)",
                    (service_id, receipt_id, version, payload),
                )
            for receipt_id, payload in actions:
                connection.execute(
                    "INSERT INTO service_actions VALUES (?, ?, ?, ?)",
                    (service_id, receipt_id, version, payload),
                )
            connection.commit()
        except sqlite3.IntegrityError as exc:
            connection.rollback()
            raise ServiceRecordConflict("duplicate service event or action") from exc
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()
        return _record(service_id, principal, version, snapshot)


def _record(service_id: str, principal: str, version: int, snapshot: str) -> dict[str, Any]:
    return {
        "service_id": service_id,
        "principal": principal,
        "version": version,
        "snapshot": json.loads(snapshot),
    }


def _identifier(value: Any, field: str) -> str:
    if not isinstance(value, str) or _IDENTIFIER.fullmatch(value) is None:
        raise ServiceRecordError(f"{field} must be an ASCII identifier of 1 to 128 characters")
    return value


def _object_json(value: Any, field: str, limit: int) -> str:
    if not isinstance(value, dict):
        raise ServiceRecordError(f"{field} must be an object")
    _json_tree(value)
    try:
        payload = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if len(payload.encode("utf-8")) > limit:
            raise ServiceRecordError(f"{field} exceeds its byte limit")
    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        raise ServiceRecordError(f"{field} must contain bounded JSON data") from exc
    return payload


def _json_tree(value: Any, depth: int = 0, counter: list[int] | None = None) -> None:
    counter = [0] if counter is None else counter
    counter[0] += 1
    if depth > 32 or counter[0] > 4096:
        raise ServiceRecordError("JSON nesting or field count exceeds its limit")
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ServiceRecordError("JSON object keys must be strings")
            _json_tree(item, depth + 1, counter)
    elif isinstance(value, list):
        for item in value:
            _json_tree(item, depth + 1, counter)
    elif value is not None and type(value) not in (str, int, float, bool):
        raise ServiceRecordError("value is not JSON data")


def _receipts(value: Any, field: str, id_field: str) -> list[tuple[str, str]]:
    if not isinstance(value, list) or len(value) > MAX_BATCH_ITEMS:
        raise ServiceRecordError(f"{field} must be an array of at most {MAX_BATCH_ITEMS} objects")
    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in value:
        payload = _object_json(item, field, MAX_RECEIPT_BYTES)
        receipt_id = _identifier(item.get(id_field), id_field)
        if receipt_id in seen:
            raise ServiceRecordConflict(f"duplicate {id_field} in request")
        seen.add(receipt_id)
        result.append((receipt_id, payload))
    return result
