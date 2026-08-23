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
from .config import GatewayConfig, validate_control_owner
from .contract import ContractCodec, ContractError, PropertyReport
from .mqtt import ApplicationSubscriber
from .state import StateStore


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
    ) -> None:
        self.config = config
        self.control_owner = validate_control_owner(config.control_owner)
        self.codec = codec
        self.executor = executor
        self.local_root = Path(local_root)
        self.state = StateStore(config.stale_after_seconds)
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
            should_restore_auto = restore_auto or self.control_owner == "agent"
            if should_restore_auto:
                request_id = f"gateway-restore-{uuid.uuid4().hex}"
                try:
                    candidate = self.executor.execute(
                        make_command(
                            self.config.logical_device_id,
                            request_id,
                            "set_control_mode",
                            {"mode": "AUTO"},
                        )
                    )
                    if isinstance(candidate, dict):
                        restored = candidate
                    else:
                        restored = {
                            "request_id": request_id,
                            "status": "UNKNOWN",
                            "error": {
                                "code": "RESULT_TIMEOUT",
                                "message": "AUTO restoration returned an invalid result",
                            },
                        }
                except BaseException as exc:
                    restored = {
                        "request_id": request_id,
                        "status": "UNKNOWN",
                        "error": {
                            "code": "RESULT_TIMEOUT",
                            "message": f"AUTO restoration raised {_error_text(exc)}",
                        },
                    }
                try:
                    self.evidence.write("CONTROL_MODE_AUTO", restored)
                except BaseException as exc:
                    cleanup_errors.append(f"AUTO evidence: {_error_text(exc)}")
                if restored.get("status") != "SUCCESS":
                    cleanup_errors.append(
                        f"AUTO restoration was not confirmed: {restored}"
                    )

            with self._status_lock:
                self._status["mqtt_connected"] = False
                self._status["stopped_at"] = _utc_now()
                self._status["restore_result"] = restored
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
        return status

    def _on_property(self, raw: bytes) -> None:
        try:
            report = self.codec.parse_property_report(raw)
            if not self._matches_property(report):
                return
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
            self._status["last_property_at"] = observed_at
            self._status["last_presence"] = presence
            self._status["last_power"] = power
        observation = {
            "presence": presence,
            "power": power,
            "source": "IOTDA_PROPERTY_REPORT",
            "event_time": report.event_time,
        }
        self.evidence.write("PROPERTY_REPORT", observation)
        if self.control_owner == "presence_policy":
            self._enqueue_observation(observation)
        self._write_status()

    def _on_contract(self, raw: bytes) -> None:
        try:
            message = self.codec.parse_contract_message(raw)
        except ContractError as exc:
            self._record_contract_violation(str(exc))
            return
        if message.cloud_device_id and message.cloud_device_id != self.config.cloud_device_id:
            return
        if message.logical_device_id != self.config.logical_device_id:
            return
        if _is_stale_event(message.event_time, self.config.stale_after_seconds):
            self.evidence.write(
                "STALE_CONTRACT_DROPPED",
                {"event_time": message.event_time, "type": message.type},
            )
            return
        accepted = self.state.ingest(message)
        if not accepted:
            return
        with self._status_lock:
            self._status["last_contract_at"] = _utc_now()
        self.evidence.write("CONTRACT_MESSAGE", message.payload)
        if message.type == "state" and self.control_owner == "presence_policy":
            sensors = message.payload["sensors"]
            light = message.payload["actuators"]["light"]["reported"]
            self._enqueue_observation(
                {
                    "presence": sensors["motion_detected"],
                    "power": light["power"],
                    "source": "DEVICE_CONTRACT_STATE",
                    "boot_id": message.payload["boot_id"],
                    "seq": message.payload["seq"],
                }
            )
        self._write_status()

    def _matches_property(self, report: PropertyReport) -> bool:
        return (
            (not report.cloud_device_id or report.cloud_device_id == self.config.cloud_device_id)
            and report.service_id == self.config.service_id
        )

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
