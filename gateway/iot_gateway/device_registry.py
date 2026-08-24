from __future__ import annotations

import threading
from typing import Any, Callable

from .state import StateStore


class DeviceStateRegistry:
    """Generic multi-device state partition.

    Each logical device id owns an independent StateStore so state, events,
    command results and availability are isolated per device. Core logic never
    hard-codes a specific device id; devices are registered on first ingest or
    explicitly via ``register``.
    """

    def __init__(self, stale_after_seconds: float = 15.0) -> None:
        self._stale_after_seconds = stale_after_seconds
        self._lock = threading.Lock()
        self._stores: dict[str, StateStore] = {}

    def register(self, logical_device_id: str) -> StateStore:
        with self._lock:
            store = self._stores.get(logical_device_id)
            if store is None:
                store = StateStore(self._stale_after_seconds)
                self._stores[logical_device_id] = store
            return store

    def known_devices(self) -> list[str]:
        with self._lock:
            return sorted(self._stores)

    def store_for(self, logical_device_id: str) -> StateStore | None:
        with self._lock:
            return self._stores.get(logical_device_id)

    def ingest(self, logical_device_id: str, payload: dict[str, Any]) -> bool:
        store = self.register(logical_device_id)
        return store.ingest_payload(payload)

    def snapshot(self, logical_device_id: str) -> dict[str, Any] | None:
        with self._lock:
            store = self._stores.get(logical_device_id)
        return store.snapshot() if store is not None else None

    def subscribe_events(
        self, logical_device_id: str, callback: Callable[[dict[str, Any]], None]
    ) -> Callable[[], None] | None:
        store = self.register(logical_device_id)
        return store.subscribe_events(callback)

    def event_subscriber_count(self, logical_device_id: str) -> int:
        with self._lock:
            store = self._stores.get(logical_device_id)
        return store.event_subscriber_count() if store is not None else 0

    def set_offline(self, logical_device_id: str, offline: bool) -> None:
        store = self.register(logical_device_id)
        store.set_offline(offline)
