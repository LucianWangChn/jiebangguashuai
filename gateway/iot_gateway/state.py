from __future__ import annotations

import copy
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable

from .contract import ContractMessage


class StateStore:
    def __init__(self, stale_after_seconds: float = 15.0) -> None:
        self.stale_after_seconds = stale_after_seconds
        self._lock = threading.Lock()
        self._state: dict[str, Any] | None = None
        self._received_monotonic = 0.0
        self._received_at = ""
        self._boot_id = ""
        self._last_seq = -1
        self._retired_boot_ids: set[str] = set()
        self._explicitly_offline = False
        self._event_callbacks: dict[int, Callable[[dict[str, Any]], None]] = {}
        self._next_subscription_id = 1
        self._command_results: dict[str, dict[str, Any]] = {}

    def ingest(self, message: ContractMessage) -> bool:
        return self.ingest_payload(message.payload)

    def ingest_payload(self, payload: dict[str, Any]) -> bool:
        message_type = str(payload.get("type", ""))
        callbacks: list[Callable[[dict[str, Any]], None]] = []
        with self._lock:
            boot_id = str(payload.get("boot_id", ""))
            seq = int(payload.get("seq", -1))
            if boot_id == self._boot_id and seq <= self._last_seq:
                return False
            if boot_id != self._boot_id:
                # A delayed packet from an older boot must not make that boot
                # active again. boot_id has no sortable meaning, so remember
                # every boot that has already been superseded.
                if boot_id in self._retired_boot_ids:
                    return False
                if self._boot_id:
                    self._retired_boot_ids.add(self._boot_id)
            self._boot_id = boot_id
            self._last_seq = seq
            self._explicitly_offline = False
            if message_type == "state":
                self._state = copy.deepcopy(payload)
                self._received_monotonic = time.monotonic()
                self._received_at = _utc_now()
            elif message_type == "event":
                callbacks = list(self._event_callbacks.values())
            elif message_type == "command_result":
                request_id = str(payload.get("request_id", ""))
                if request_id:
                    self._command_results[request_id] = copy.deepcopy(payload)
        for callback in callbacks:
            callback(copy.deepcopy(payload))
        return True

    def subscribe_events(
        self, callback: Callable[[dict[str, Any]], None]
    ) -> Callable[[], None]:
        """Subscribe to DeviceEvent messages and return an idempotent unsubscribe.

        Callbacks run after the store lock has been released.  A transport callback
        must therefore remain non-blocking; the HTTP SSE layer only enqueues a deep
        copy into its own bounded client queue and never writes a socket here.
        """
        with self._lock:
            subscription_id = self._next_subscription_id
            self._next_subscription_id += 1
            self._event_callbacks[subscription_id] = callback

        def unsubscribe() -> None:
            with self._lock:
                self._event_callbacks.pop(subscription_id, None)

        return unsubscribe

    def event_subscriber_count(self) -> int:
        """Return the current subscriber count for health checks and tests."""
        with self._lock:
            return len(self._event_callbacks)

    def set_offline(self, offline: bool) -> None:
        with self._lock:
            self._explicitly_offline = offline

    def snapshot(self) -> dict[str, Any] | None:
        with self._lock:
            if self._state is None:
                return None
            age_seconds = max(0.0, time.monotonic() - self._received_monotonic)
            if self._explicitly_offline:
                availability = "OFFLINE"
            elif age_seconds <= self.stale_after_seconds:
                availability = "ONLINE"
            else:
                availability = "STALE"
            return {
                "device": copy.deepcopy(self._state),
                "gateway": {
                    "availability": availability,
                    "last_state_age_ms": int(age_seconds * 1000),
                    "received_at": self._received_at,
                },
            }

    def command_result(self, request_id: str) -> dict[str, Any] | None:
        with self._lock:
            result = self._command_results.get(request_id)
            return copy.deepcopy(result) if result is not None else None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
