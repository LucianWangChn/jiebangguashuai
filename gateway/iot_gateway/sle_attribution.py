from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any


class SleFrameError(ValueError):
    pass


@dataclass(frozen=True)
class SleFrameOutcome:
    accepted: bool
    reason: str
    attributed_device_id: str


class SleFrameAcceptor:
    """SLE T-to-G frame attribution and ordering semantics.

    Maintains per-source (T node) boot_id / seq state. Rejects duplicate seq
    within the same boot, out-of-order seq, and frames from a retired boot_id.
    A disconnect is surfaced when a boot_id changes; the previous boot is
    retired so delayed packets cannot resurrect it. Attribution is keyed by the
    frame ``device_id`` so the G bridge never confuses two T nodes.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._boot: dict[str, str] = {}
        self._last_seq: dict[str, int] = {}
        self._retired: dict[str, set[str]] = {}

    def ingest(self, frame: dict[str, Any]) -> SleFrameOutcome:
        device_id = str(frame.get("device_id", ""))
        if not device_id:
            raise SleFrameError("SLE frame missing device_id attribution")
        boot_id = str(frame.get("boot_id", ""))
        if not boot_id:
            raise SleFrameError("SLE frame missing boot_id")
        seq = int(frame.get("seq", -1))
        if seq < 0:
            raise SleFrameError("SLE frame seq must be non-negative")
        with self._lock:
            retired = self._retired.setdefault(device_id, set())
            current_boot = self._boot.get(device_id)
            last_seq = self._last_seq.get(device_id, -1)
            if boot_id in retired:
                return SleFrameOutcome(False, "retired_boot", device_id)
            if current_boot is not None and boot_id != current_boot:
                retired.add(current_boot)
                self._boot[device_id] = boot_id
                self._last_seq[device_id] = seq
                return SleFrameOutcome(True, "new_boot", device_id)
            if current_boot is not None and seq <= last_seq:
                return SleFrameOutcome(False, "duplicate_or_out_of_order", device_id)
            self._boot[device_id] = boot_id
            self._last_seq[device_id] = seq
            return SleFrameOutcome(True, "ordered", device_id)

    def is_linked(self, device_id: str) -> bool:
        with self._lock:
            return device_id in self._boot

    def reset(self, device_id: str) -> None:
        with self._lock:
            self._boot.pop(device_id, None)
            self._last_seq.pop(device_id, None)
            self._retired.pop(device_id, None)
