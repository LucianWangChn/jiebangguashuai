from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any

from .config import LIGHTING_SCHEMA_VERSION, DeviceRoute, GatewayConfig
from .iotda import IoTDAClient, IoTDAError


class CommandLedger:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else None
        self._lock = threading.Lock()
        self._entries: dict[str, dict[str, Any]] = {}
        if self.path is not None and self.path.exists():
            value = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(value, dict):
                self._entries = value

    def lookup(self, request_id: str, fingerprint: str) -> tuple[str, dict[str, Any] | None]:
        with self._lock:
            entry = self._entries.get(request_id)
            if entry is None:
                return "MISS", None
            if entry.get("fingerprint") != fingerprint:
                return "CONFLICT", None
            result = entry.get("result")
            return "HIT", dict(result) if isinstance(result, dict) else None

    def store(self, request_id: str, fingerprint: str, result: dict[str, Any]) -> None:
        with self._lock:
            self._entries[request_id] = {"fingerprint": fingerprint, "result": result}
            if self.path is not None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temporary = self.path.with_suffix(self.path.suffix + ".tmp")
                temporary.write_text(
                    json.dumps(self._entries, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                temporary.replace(self.path)


class CommandExecutor:
    def __init__(
        self,
        client: IoTDAClient,
        config: GatewayConfig,
        ledger: CommandLedger | None = None,
    ) -> None:
        self.client = client
        self.config = config
        self.ledger = ledger or CommandLedger()
        self._execute_lock = threading.Lock()

    def execute(
        self, command: dict[str, Any], availability: str | None = None
    ) -> dict[str, Any]:
        # One WS63 command is in flight at a time. This also makes ledger lookup
        # plus execution atomic for concurrent retries of the same request_id.
        with self._execute_lock:
            return self._execute_locked(command, availability)

    def _execute_locked(
        self, command: dict[str, Any], availability: str | None
    ) -> dict[str, Any]:
        request_id, name, args, route = self._validate(command)
        fingerprint = _fingerprint(route.logical_device_id, name, args)
        ledger_state, cached = self.ledger.lookup(request_id, fingerprint)
        if ledger_state == "HIT" and cached is not None:
            return cached
        if ledger_state == "CONFLICT":
            return _failed(
                request_id,
                "REQUEST_ID_CONFLICT",
                "request_id was already used for a different command",
            )

        if availability in ("STALE", "OFFLINE"):
            code = "STALE_STATE" if availability == "STALE" else "DEVICE_OFFLINE"
            result = _failed(
                request_id,
                code,
                f"command is not executed while device availability={availability}",
            )
            self.ledger.store(request_id, fingerprint, result)
            return result

        try:
            response = self.client.send_command(
                route.cloud_device_id,
                route.service_id,
                name,
                args,
            )
            device_response = response.get("response")
            if not isinstance(device_response, dict):
                result = _unknown(request_id, "IoTDA did not return a device command response")
            elif int(device_response.get("result_code", 1)) != 0:
                paras = device_response.get("paras")
                error_code = (
                    str(paras.get("error_code", "ROUTING_ERROR"))
                    if isinstance(paras, dict)
                    else "ROUTING_ERROR"
                )
                result = _failed(request_id, error_code, f"device rejected {name}")
            elif name == "set_light":
                expected = {"power": args["power"]}
                matched, _reported = self.client.wait_for_shadow(
                    route.cloud_device_id, route.service_id, expected
                )
                result = (
                    _success(request_id, {"light": {"power": args["power"]}})
                    if matched
                    else _unknown(request_id, "device ACK arrived but shadow readback timed out")
                )
            else:
                result = _success(request_id, {"control_mode": args["mode"]})
        except IoTDAError as exc:
            result = _unknown(request_id, str(exc))

        self.ledger.store(request_id, fingerprint, result)
        return result

    def _validate(
        self, command: dict[str, Any]
    ) -> tuple[str, str, dict[str, Any], DeviceRoute]:
        if (
            command.get("schema_version") != LIGHTING_SCHEMA_VERSION
            or command.get("type") != "command"
        ):
            raise ValueError("command must use Device Contract v0.1-rc1")
        request_id = str(command.get("request_id", ""))
        if not request_id:
            raise ValueError("command.request_id is required")
        logical_device_id = str(command.get("device_id", ""))
        route = self.config.route_for_logical(logical_device_id)
        if route is None:
            raise ValueError("command.device_id does not match a configured logical device")
        if not route.command_enabled or route.schema_version != LIGHTING_SCHEMA_VERSION:
            raise ValueError("command.device_id is configured as a read-only device")
        name = str(command.get("command", ""))
        args = command.get("args")
        if not isinstance(args, dict):
            raise ValueError("command.args must be an object")
        if name == "set_light" and args == {"power": args.get("power")}:
            if args["power"] not in ("ON", "OFF"):
                raise ValueError("set_light requires args.power=ON or OFF")
        elif name == "set_control_mode" and args == {"mode": args.get("mode")}:
            if args["mode"] not in ("AUTO", "REMOTE"):
                raise ValueError("set_control_mode requires args.mode=AUTO or REMOTE")
        else:
            raise ValueError(f"unsupported or invalid command: {name}")
        return request_id, name, dict(args), route


def make_command(
    logical_device_id: str, request_id: str, name: str, args: dict[str, Any]
) -> dict[str, Any]:
    return {
        "schema_version": "0.1-rc1",
        "type": "command",
        "request_id": request_id,
        "device_id": logical_device_id,
        "command": name,
        "args": dict(args),
    }


def _fingerprint(device_id: str, name: str, args: dict[str, Any]) -> str:
    raw = json.dumps(
        {"device_id": device_id, "command": name, "args": args},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _success(request_id: str, reported: dict[str, Any]) -> dict[str, Any]:
    return {"request_id": request_id, "status": "SUCCESS", "result": {"reported": reported}}


def _failed(request_id: str, code: str, message: str) -> dict[str, Any]:
    allowed = {
        "INVALID_ARGUMENT",
        "UNKNOWN_DEVICE",
        "MODE_CONFLICT",
        "ACTUATOR_ERROR",
        "UNSUPPORTED_COMMAND",
        "REQUEST_ID_CONFLICT",
        "STALE_STATE",
        "DEVICE_OFFLINE",
        "ROUTING_ERROR",
    }
    safe_code = code if code in allowed else "ROUTING_ERROR"
    return {
        "request_id": request_id,
        "status": "FAILED",
        "error": {"code": safe_code, "message": message},
    }


def _unknown(request_id: str, message: str) -> dict[str, Any]:
    return {
        "request_id": request_id,
        "status": "UNKNOWN",
        "error": {"code": "RESULT_TIMEOUT", "message": message},
    }
