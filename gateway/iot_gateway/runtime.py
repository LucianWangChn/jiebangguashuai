from __future__ import annotations

import json
import queue
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .command import CommandExecutor, make_command
from .config import (
    LIGHTING_SCHEMA_VERSION,
    DeviceRoute,
    GatewayConfig,
    validate_control_owner,
)
from .contract import ContractCodec, ContractError, PropertyReport
from .device_registry import DeviceStateRegistry
from .env_contract import EnvContractCodec
from .mqtt import ApplicationSubscriber
from .routing import ContractSchemaRouter


class GatewayShutdownError(RuntimeError):
    """Raised after all shutdown steps ran but safety could not be confirmed."""


class EvidenceWriter:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self._lock = threading.Lock()

    def write(self, event: str, data: dict[str, Any]) -> None:
        record = {"at": _utc_now(), "event": event, "data": data}
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            with (self.root / "gateway.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


class GatewayRuntime:
    def __init__(
        self,
        config: GatewayConfig,
        codec: ContractCodec,
        executor: CommandExecutor,
        local_root: str | Path,
        env_codec: EnvContractCodec | None = None,
    ) -> None:
        self.config = config
        self.control_owner = validate_control_owner(config.control_owner)
        self.codec = codec
        self.executor = executor
        self.local_root = Path(local_root)
        routes = _routes_for_config(config)
        self.contracts = ContractSchemaRouter(routes, codec, env_codec)
        self.primary_route = self.contracts.require_route(config.logical_device_id)
        self._lighting_command_routes = tuple(
            route
            for route in routes
            if route.schema_version == LIGHTING_SCHEMA_VERSION and route.command_enabled
        )
        self._primary_supports_lighting_commands = (
            self.primary_route.schema_version == LIGHTING_SCHEMA_VERSION
            and self.primary_route.command_enabled
        )
        self.state_registry = DeviceStateRegistry(config.stale_after_seconds)
        for route in routes:
            self.state_registry.register(route.logical_device_id)
        # Compatibility alias for the original single-device Runtime/API/tests.
        self.state = self.state_registry.register(config.logical_device_id)
        self.evidence = EvidenceWriter(self.local_root / "evidence")
        self.stop_event = threading.Event()
        self._observations: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=32)
        self._worker: threading.Thread | None = None
        self._subscriber = ApplicationSubscriber(
            config,
            self._on_property,
            self._on_contract,
            self._on_error,
        )
        self._status_lock = threading.Lock()
        self._status_file_lock = threading.Lock()
        self._lifecycle_lock = threading.RLock()
        self._started = False
        self._stop_complete = False
        self._stop_error: GatewayShutdownError | None = None
        self._status: dict[str, Any] = {
            "started_at": "",
            "stopped_at": "",
            "control_owner": self.control_owner,
            "mqtt_connected": False,
            "restore_result": None,
            "restore_results_by_device": {},
            "cleanup_errors": [],
            "last_property_at": "",
            "last_contract_at": "",
            "last_error": "",
            "last_error_at": "",
            "last_recovered_at": "",
            "error_count": 0,
            "contract_violation_count": 0,
            "last_contract_violation": "",
            "last_presence": None,
            "last_power": "",
            "last_properties_by_device": {},
            "last_policy_result": None,
            "presence_roundtrip_verified": False,
            "presence_roundtrip_evidence": "",
        }
        self._last_policy_presence: bool | None = None
        self._last_policy_target = ""
        self._last_policy_success_at = 0.0

    def start(self) -> None:
        with self._lifecycle_lock:
            if self._started:
                return
            if self._stop_complete:
                raise RuntimeError("gateway runtime cannot be restarted after stop")
            self.config.require_device()
            try:
                self.evidence.write(
                    "CONTROL_OWNER_SELECTED",
                    {
                        "control_owner": self.control_owner,
                        "presence_policy_enabled": self.control_owner == "presence_policy",
                    },
                )
                if self.control_owner == "presence_policy":
                    remote = self.executor.execute(
                        make_command(
                            self.config.logical_device_id,
                            f"gateway-mode-{uuid.uuid4().hex}",
                            "set_control_mode",
                            {"mode": "REMOTE"},
                        )
                    )
                    self.evidence.write("CONTROL_MODE_REMOTE", remote)
                    # FAILED and UNKNOWN are both unsafe here: the command may
                    # already have reached the device even when confirmation
                    # was lost, so startup rollback must still restore AUTO.
                    if remote.get("status") != "SUCCESS":
                        raise RuntimeError(f"failed to confirm REMOTE mode: {remote}")
                if self.control_owner == "presence_policy":
                    self._worker = threading.Thread(
                        target=self._policy_loop, name="gateway-policy", daemon=True
                    )
                    self._worker.start()
                self._subscriber.start()
                with self._status_lock:
                    self._status["started_at"] = _utc_now()
                    self._status["mqtt_connected"] = True
                self._write_status()
                self.evidence.write("GATEWAY_STARTED", self.public_status())
                self._started = True
            except BaseException as startup_error:
                try:
                    # Startup is transactional. Even a REMOTE UNKNOWN, an
                    # evidence/status failure, or KeyboardInterrupt rolls back
                    # every partial side effect and makes a best-effort AUTO.
                    self.stop(restore_auto=True)
                except BaseException as shutdown_error:
                    detail = (
                        f"startup error={_error_text(startup_error)}; "
                        f"rollback error={_error_text(shutdown_error)}"
                    )
                    if hasattr(startup_error, "add_note"):
                        startup_error.add_note(detail)
                    if isinstance(startup_error, (KeyboardInterrupt, SystemExit)):
                        raise
                    raise RuntimeError(
                        f"gateway startup rollback incomplete: {detail}"
                    ) from startup_error
                if isinstance(
                    startup_error,
                    (KeyboardInterrupt, SystemExit, ValueError, RuntimeError, TimeoutError),
                ):
                    raise
                raise RuntimeError(
                    f"gateway startup failed: {_error_text(startup_error)}"
                ) from startup_error

    def stop(self, restore_auto: bool = True) -> None:
        with self._lifecycle_lock:
            if self._stop_complete:
                if self._stop_error is not None:
                    raise self._stop_error
                return

            self.stop_event.set()
            cleanup_errors: list[str] = []

            try:
                self._subscriber.stop()
            except BaseException as exc:
                cleanup_errors.append(f"subscriber.stop: {_error_text(exc)}")

            if self._worker is not None:
                try:
                    # The policy worker can be inside a cloud command. AUTO may
                    # only be sent after that command has returned; a bounded
                    # join would allow the worker to issue a later device
                    # command after AUTO. Retry an interrupted join until the
                    # worker is definitively stopped.
                    while self._worker.is_alive():
                        try:
                            self._worker.join()
                        except BaseException as exc:
                            cleanup_errors.append(
                                f"policy worker join interrupted: {_error_text(exc)}"
                            )
                finally:
                    self._worker = None

            restored: dict[str, Any] | None = None
            restore_results: dict[str, dict[str, Any]] = {}
            if self.control_owner == "agent":
                # Agent may have switched any command-enabled lighting route to
                # REMOTE. Restore every such route so stopping the shared
                # Gateway cannot strand a secondary device without local
                # autonomy.
                restore_routes = self._lighting_command_routes
            elif restore_auto and self._primary_supports_lighting_commands:
                # The built-in presence policy only takes ownership of the
                # primary route, so it must not mutate unrelated lighting nodes
                # during shutdown.
                restore_routes = (self.primary_route,)
            else:
                restore_routes = ()
            for route in restore_routes:
                request_id = f"gateway-restore-{uuid.uuid4().hex}"
                try:
                    candidate = self.executor.execute(
                        make_command(
                            route.logical_device_id,
                            request_id,
                            "set_control_mode",
                            {"mode": "AUTO"},
                        )
                    )
                    if isinstance(candidate, dict):
                        route_result = candidate
                    else:
                        route_result = {
                            "request_id": request_id,
                            "status": "UNKNOWN",
                            "error": {
                                "code": "RESULT_TIMEOUT",
                                "message": (
                                    "AUTO restoration returned an invalid result for "
                                    f"{route.logical_device_id}"
                                ),
                            },
                        }
                except BaseException as exc:
                    route_result = {
                        "request_id": request_id,
                        "status": "UNKNOWN",
                        "error": {
                            "code": "RESULT_TIMEOUT",
                            "message": (
                                f"AUTO restoration for {route.logical_device_id} raised "
                                f"{_error_text(exc)}"
                            ),
                        },
                    }
                restore_results[route.logical_device_id] = route_result
                if route.logical_device_id == self.config.logical_device_id:
                    restored = route_result
                try:
                    self.evidence.write(
                        "CONTROL_MODE_AUTO",
                        {
                            "logical_device_id": route.logical_device_id,
                            "result": route_result,
                        },
                    )
                except BaseException as exc:
                    cleanup_errors.append(
                        f"AUTO evidence for {route.logical_device_id}: {_error_text(exc)}"
                    )
                if route_result.get("status") != "SUCCESS":
                    cleanup_errors.append(
                        f"AUTO restoration was not confirmed for "
                        f"{route.logical_device_id}: {route_result}"
                    )
            if restored is None and restore_results:
                # Compatibility alias for configurations whose primary route is
                # read-only: expose the first attempted lighting restoration.
                restored = next(iter(restore_results.values()))

            with self._status_lock:
                self._status["mqtt_connected"] = False
                self._status["stopped_at"] = _utc_now()
                self._status["restore_result"] = restored
                self._status["restore_results_by_device"] = dict(restore_results)
                self._status["cleanup_errors"] = list(cleanup_errors)

            try:
                self._write_status()
            except BaseException as exc:
                cleanup_errors.append(f"status write: {_error_text(exc)}")
                with self._status_lock:
                    self._status["cleanup_errors"] = list(cleanup_errors)

            try:
                self.evidence.write(
                    "GATEWAY_STOPPED",
                    {
                        "control_owner": self.control_owner,
                        "restore_result": restored,
                        "restore_results_by_device": restore_results,
                        "cleanup_errors": list(cleanup_errors),
                    },
                )
            except BaseException as exc:
                cleanup_errors.append(f"stop evidence: {_error_text(exc)}")
                with self._status_lock:
                    self._status["cleanup_errors"] = list(cleanup_errors)

            self._started = False
            self._stop_complete = True
            if cleanup_errors:
                self._stop_error = GatewayShutdownError(
                    "gateway shutdown incomplete: " + "; ".join(cleanup_errors)
                )
            if self._stop_error is not None:
                raise self._stop_error

    def run(self, duration_seconds: float = 0, restore_auto: bool = True) -> None:
        stop_file = self.local_root / "stop.request"
        if stop_file.exists():
            stop_file.unlink()
        self.start()
        deadline = time.monotonic() + duration_seconds if duration_seconds > 0 else None
        try:
            while not self.stop_event.wait(0.5):
                if stop_file.exists() or (deadline is not None and time.monotonic() >= deadline):
                    break
                self.refresh_connection_status()
        finally:
            self.stop(restore_auto=restore_auto)

    def public_status(self) -> dict[str, Any]:
        with self._status_lock:
            status = dict(self._status)
        status["snapshot"] = self.state.snapshot()
        if hasattr(self, "state_registry"):
            status["snapshots"] = {
                logical_device_id: self.state_registry.snapshot(logical_device_id)
                for logical_device_id in self.state_registry.known_devices()
            }
        return status

    def route_for_device(self, logical_device_id: str) -> DeviceRoute | None:
        return self.contracts.route_for_logical(logical_device_id)

    def snapshot(self, logical_device_id: str) -> dict[str, Any] | None:
        return self.state_registry.snapshot(logical_device_id)

    def subscribe_events(
        self, logical_device_id: str, callback: Any
    ) -> Any:
        route = self.route_for_device(logical_device_id)
        if route is None:
            raise ContractError(f"unknown logical device {logical_device_id!r}")
        return self.state_registry.subscribe_events(logical_device_id, callback)

    def validate_device_snapshot(
        self, logical_device_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return self.contracts.validate_device_snapshot(logical_device_id, payload)

    def validate_device_event(
        self, logical_device_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return self.contracts.validate_device_event(logical_device_id, payload)

    def validate_command(
        self, payload: dict[str, Any]
    ) -> tuple[DeviceRoute, dict[str, Any]]:
        return self.contracts.validate_command(payload)

    def validate_tool_execution_result(
        self, logical_device_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return self.contracts.validate_tool_execution_result(logical_device_id, payload)

    def _on_property(self, raw: bytes, topic: str = "") -> None:
        try:
            report = self.codec.parse_property_report(raw)
            route = self._property_route(report)
            if route is None:
                return
            if topic and route.property_topic != topic:
                raise ContractError(
                    f"property topic {topic!r} does not match route for "
                    f"{route.logical_device_id!r}"
                )
            if _is_stale_event(report.event_time, self.config.stale_after_seconds):
                self.evidence.write(
                    "STALE_PROPERTY_DROPPED", {"event_time": report.event_time}
                )
                return
            power = report.properties.get("power")
            presence = report.properties.get("presence")
            if power not in ("ON", "OFF") or not isinstance(presence, bool):
                raise ContractError(
                    "smarthome property report requires power=ON/OFF and boolean presence"
                )
        except ContractError as exc:
            self._record_contract_violation(str(exc))
            return
        observed_at = _utc_now()
        with self._status_lock:
            by_device = dict(self._status["last_properties_by_device"])
            by_device[route.logical_device_id] = {
                "observed_at": observed_at,
                "event_time": report.event_time,
                "presence": presence,
                "power": power,
            }
            self._status["last_properties_by_device"] = by_device
            if route.logical_device_id == self.config.logical_device_id:
                # Preserve the legacy scalar status as an alias for the primary
                # lighting route. Secondary routes remain visible only in the
                # explicitly partitioned per-device map above.
                self._status["last_property_at"] = observed_at
                self._status["last_presence"] = presence
                self._status["last_power"] = power
        observation = {
            "logical_device_id": route.logical_device_id,
            "presence": presence,
            "power": power,
            "source": "IOTDA_PROPERTY_REPORT",
            "event_time": report.event_time,
        }
        self.evidence.write("PROPERTY_REPORT", observation)
        if (
            self.control_owner == "presence_policy"
            and route.logical_device_id == self.config.logical_device_id
        ):
            self._enqueue_observation(observation)
        self._write_status()

    def _on_contract(self, raw: bytes, topic: str = "") -> None:
        try:
            routed = self.contracts.parse_contract_message(raw)
        except ContractError as exc:
            self._record_contract_violation(str(exc))
            return
        message = routed.message
        route = routed.route
        if topic and route.contract_topic != topic:
            self._record_contract_violation(
                f"contract topic {topic!r} does not match route for "
                f"{route.logical_device_id!r}"
            )
            return
        if _is_stale_event(message.event_time, self.config.stale_after_seconds):
            self.evidence.write(
                "STALE_CONTRACT_DROPPED",
                {"event_time": message.event_time, "type": message.type},
            )
            return
        accepted = self.state_registry.ingest(route.logical_device_id, message.payload)
        if not accepted:
            return
        with self._status_lock:
            self._status["last_contract_at"] = _utc_now()
        self.evidence.write("CONTRACT_MESSAGE", message.payload)
        if (
            message.type == "state"
            and self.control_owner == "presence_policy"
            and route.logical_device_id == self.config.logical_device_id
            and route.schema_version == LIGHTING_SCHEMA_VERSION
        ):
            sensors = message.payload["sensors"]
            light = message.payload["actuators"]["light"]["reported"]
            self._enqueue_observation(
                {
                    "logical_device_id": route.logical_device_id,
                    "presence": sensors["motion_detected"],
                    "power": light["power"],
                    "source": "DEVICE_CONTRACT_STATE",
                    "boot_id": message.payload["boot_id"],
                    "seq": message.payload["seq"],
                }
            )
        self._write_status()

    def _property_route(self, report: PropertyReport) -> DeviceRoute | None:
        matcher = getattr(self.config, "match_property_route", None)
        if callable(matcher):
            return matcher(report.cloud_device_id, report.service_id)
        if (
            (not report.cloud_device_id or report.cloud_device_id == self.config.cloud_device_id)
            and report.service_id == self.config.service_id
        ):
            return self.contracts.require_route(self.config.logical_device_id)
        return None

    def _matches_property(self, report: PropertyReport) -> bool:
        return self._property_route(report) is not None

    def _enqueue_observation(self, observation: dict[str, Any]) -> None:
        try:
            self._observations.put_nowait(observation)
        except queue.Full:
            try:
                self._observations.get_nowait()
            except queue.Empty:
                pass
            self._observations.put_nowait(observation)

    def _policy_loop(self) -> None:
        if self.control_owner != "presence_policy":
            return
        while not self.stop_event.is_set():
            try:
                observation = self._observations.get(timeout=0.5)
            except queue.Empty:
                continue
            presence = bool(observation["presence"])
            current_power = str(observation["power"])
            desired_power = "ON" if presence else "OFF"
            if self._last_policy_presence == presence and current_power == desired_power:
                continue
            if (
                self._last_policy_target == desired_power
                and time.monotonic() - self._last_policy_success_at < 2.0
            ):
                continue
            self._last_policy_presence = presence
            if current_power == desired_power:
                result: dict[str, Any] = {
                    "request_id": "",
                    "status": "SUCCESS",
                    "result": {"reported": {"light": {"power": current_power}}},
                    "decision": "NOOP_ALREADY_MATCHED",
                }
            else:
                request_id = f"presence-{uuid.uuid4().hex}"
                result = self.executor.execute(
                    make_command(
                        self.config.logical_device_id,
                        request_id,
                        "set_light",
                        {"power": desired_power},
                    )
                )
                result = dict(result)
                result["decision"] = "PRESENCE_TO_LIGHT"
                result["presence"] = presence
                result["desired_power"] = desired_power
                result["observation_source"] = observation["source"]
            if result.get("status") == "SUCCESS":
                self._last_policy_target = desired_power
                self._last_policy_success_at = time.monotonic()
            with self._status_lock:
                self._status["last_policy_result"] = result
            if result.get("decision") == "PRESENCE_TO_LIGHT" and result.get("status") == "SUCCESS":
                self._record_presence_roundtrip(observation, result)
            self.evidence.write("POLICY_RESULT", result)
            self._write_status()

    def _on_error(self, message: str) -> None:
        with self._status_lock:
            self._status["last_error"] = message[:500]
            self._status["last_error_at"] = _utc_now()
            self._status["error_count"] += 1
        self.evidence.write("ERROR", {"message": message[:500]})
        self._write_status()

    def _record_contract_violation(self, message: str) -> None:
        with self._status_lock:
            self._status["contract_violation_count"] += 1
            self._status["last_contract_violation"] = message[:500]
        self.evidence.write("CONTRACT_VIOLATION", {"message": message[:500]})
        self._write_status()

    def _record_presence_roundtrip(
        self, observation: dict[str, Any], result: dict[str, Any]
    ) -> None:
        path = self.local_root / "evidence" / "presence-roundtrip.json"
        payload = {
            "schema_version": "1.0",
            "verified_at": _utc_now(),
            "logical_device_id": self.config.logical_device_id,
            "cloud_device_id": self.config.cloud_device_id,
            "observation": observation,
            "command_result": result,
            "snapshot": self.state.snapshot(),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_json_atomic(path, payload)
        with self._status_lock:
            self._status["presence_roundtrip_verified"] = True
            self._status["presence_roundtrip_evidence"] = str(path)
        self.evidence.write("PRESENCE_ROUNDTRIP_VERIFIED", payload)

    def refresh_connection_status(self) -> None:
        connected = self._subscriber.connected.is_set()
        # The Gateway cannot treat cached sensor data as current fact while its
        # application-side MQTT connection is explicitly down.  Reconnection
        # clears OFFLINE; normal age-based ONLINE/STALE calculation then resumes.
        if hasattr(self, "state_registry"):
            for logical_device_id in self.state_registry.known_devices():
                self.state_registry.set_offline(logical_device_id, not connected)
        else:
            self.state.set_offline(not connected)
        with self._status_lock:
            was_connected = bool(self._status["mqtt_connected"])
            self._status["mqtt_connected"] = connected
            if (
                connected
                and not was_connected
                and str(self._status["last_error"]).startswith("MQTTS ")
            ):
                self._status["last_error"] = ""
                self._status["last_recovered_at"] = _utc_now()
        self._write_status()

    def _write_status(self) -> None:
        with self._status_file_lock:
            self.local_root.mkdir(parents=True, exist_ok=True)
            path = self.local_root / "status.json"
            _write_json_atomic(path, self.public_status())


def _write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    for attempt in range(20):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            # Windows cannot replace a file while another process has it open
            # without FILE_SHARE_DELETE (for example, a concurrent Status read).
            time.sleep(0.05)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _error_text(error: BaseException) -> str:
    message = str(error).strip()
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


def _is_stale_event(event_time: str, maximum_age_seconds: float) -> bool:
    if not event_time:
        return False
    try:
        if event_time.endswith("Z") and len(event_time) == 16:
            observed = datetime.strptime(event_time, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        else:
            observed = datetime.fromisoformat(event_time.replace("Z", "+00:00"))
            if observed.tzinfo is None:
                observed = observed.replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    age = (datetime.now(timezone.utc) - observed).total_seconds()
    return age > maximum_age_seconds or age < -maximum_age_seconds


def _routes_for_config(config: GatewayConfig) -> tuple[DeviceRoute, ...]:
    routes = tuple(getattr(config, "routes", ()))
    if routes:
        return routes
    return (
        DeviceRoute(
            logical_device_id=str(config.logical_device_id),
            cloud_device_id=str(config.cloud_device_id),
            product_id=str(getattr(config, "product_id", "legacy-product")),
            service_id=str(getattr(config, "service_id", "smarthome")),
            schema_version=LIGHTING_SCHEMA_VERSION,
            property_topic=str(getattr(config, "property_topic", "sensor_data")),
            contract_topic=str(getattr(config, "contract_topic", "device_contract")),
            command_enabled=True,
            primary=True,
        ),
    )
