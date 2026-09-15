"""Safe event-to-Agent orchestration for the finals no-hardware demo.

This module never controls a device directly. It converts fresh, authorized
mock events into the canonical natural-language request used by Product Agent.
STALE/OFFLINE snapshots suspend autonomy; recovery requires a fresh resync.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Protocol


class Availability(str, Enum):
    ONLINE = "ONLINE"
    STALE = "STALE"
    OFFLINE = "OFFLINE"


class AutonomyState(str, Enum):
    ENABLED = "ENABLED"
    SUSPENDED = "SUSPENDED"


@dataclass(frozen=True)
class DeviceSnapshot:
    availability: Availability
    motion_detected: bool
    is_bright: bool
    light_power: str = "OFF"
    seq: int = 0


@dataclass(frozen=True)
class DeviceEvent:
    name: str
    from_value: bool | str | None
    to_value: bool | str | None


class EventSource(Protocol):
    def snapshot(self) -> DeviceSnapshot: ...
    def subscribe(self, callback: Callable[[DeviceEvent], None]) -> Callable[[], None]: ...


class MockEventSource:
    """Deterministic EventSource used before the real Gateway/WS63 is available."""

    def __init__(self) -> None:
        self._snapshot = DeviceSnapshot(Availability.ONLINE, False, False, "OFF", 1)
        self._callback: Callable[[DeviceEvent], None] | None = None

    def snapshot(self) -> DeviceSnapshot:
        return self._snapshot

    def subscribe(self, callback: Callable[[DeviceEvent], None]) -> Callable[[], None]:
        self._callback = callback
        def unsubscribe() -> None:
            if self._callback is callback:
                self._callback = None
        return unsubscribe

    def set_availability(self, availability: Availability) -> None:
        previous = self._snapshot.availability
        self._snapshot = DeviceSnapshot(
            availability,
            self._snapshot.motion_detected,
            self._snapshot.is_bright,
            self._snapshot.light_power,
            self._snapshot.seq + 1,
        )
        self._emit(DeviceEvent("availability_changed", previous.value, availability.value))

    def set_brightness(self, is_bright: bool) -> None:
        previous = self._snapshot.is_bright
        if previous == is_bright:
            return
        self._snapshot = DeviceSnapshot(
            self._snapshot.availability,
            self._snapshot.motion_detected,
            is_bright,
            self._snapshot.light_power,
            self._snapshot.seq + 1,
        )
        self._emit(DeviceEvent("brightness_changed", previous, is_bright))

    def set_motion(self, detected: bool) -> None:
        previous = self._snapshot.motion_detected
        if previous == detected:
            return
        self._snapshot = DeviceSnapshot(
            self._snapshot.availability,
            detected,
            self._snapshot.is_bright,
            self._snapshot.light_power,
            self._snapshot.seq + 1,
        )
        self._emit(DeviceEvent("motion_changed", previous, detected))

    def _emit(self, event: DeviceEvent) -> None:
        if self._callback is not None:
            self._callback(event)


class GatewaySseEventSource:
    """Adapter for a future RealGatewayAdapter/Product-Agent binding.

    Networking deliberately stays outside this class. Injecting the snapshot
    reader and subscriber preserves the formal Product Agent boundary instead
    of opening a second direct Gateway command path from the demo layer.
    """

    def __init__(
        self,
        snapshot_reader: Callable[[], DeviceSnapshot],
        event_subscriber: Callable[[Callable[[DeviceEvent], None]], Callable[[], None]],
    ) -> None:
        self._snapshot_reader = snapshot_reader
        self._event_subscriber = event_subscriber

    def snapshot(self) -> DeviceSnapshot:
        return self._snapshot_reader()

    def subscribe(self, callback: Callable[[DeviceEvent], None]) -> Callable[[], None]:
        return self._event_subscriber(callback)


class AutonomySupervisor:
    """Suspend/resync gate in front of autonomous Agent requests."""

    def __init__(self, source: EventSource, dispatch: Callable[[str], None]) -> None:
        self.source = source
        self.dispatch = dispatch
        self.state = AutonomyState.SUSPENDED
        self.reason = "not started"
        self.resync_count = 0
        self.last_snapshot: DeviceSnapshot | None = None
        self.last_plan: str | None = None
        self.trace: list[str] = []
        self._unsubscribe: Callable[[], None] | None = None

    def start(self) -> None:
        if self._unsubscribe is not None:
            return
        self._unsubscribe = self.source.subscribe(self._on_event)
        self.refresh("startup")

    def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        self.state = AutonomyState.SUSPENDED
        self.reason = "stopped"
        self.trace.append("POLICY autonomy=SUSPENDED reason=stopped")

    def refresh(self, cause: str = "heartbeat") -> DeviceSnapshot:
        snapshot = self.source.snapshot()
        previous_state = self.state
        self.last_snapshot = snapshot
        self.trace.append(
            f"CONTEXT cause={cause} availability={snapshot.availability.value} seq={snapshot.seq}"
        )
        if snapshot.availability is not Availability.ONLINE:
            self.state = AutonomyState.SUSPENDED
            self.reason = f"device state is {snapshot.availability.value.lower()}"
            self.trace.append(f"POLICY autonomy=SUSPENDED reason={snapshot.availability.value}")
            return snapshot

        if previous_state is AutonomyState.SUSPENDED:
            self.resync_count += 1
            self.trace.append("VERIFY fresh snapshot resynced before autonomy resume")
        self.state = AutonomyState.ENABLED
        self.reason = "fresh ONLINE snapshot"
        self.trace.append("POLICY autonomy=ENABLED")
        return snapshot

    def _on_event(self, event: DeviceEvent) -> None:
        self.last_plan = None
        self.trace.append(f"EVENT name={event.name} from={event.from_value} to={event.to_value}")
        snapshot = self.refresh(f"event:{event.name}")
        if self.state is not AutonomyState.ENABLED:
            self.trace.append("PLAN NO_ACTION autonomy suspended")
            return
        if event.name != "motion_changed" or event.to_value is not True:
            self.trace.append("PLAN NO_ACTION event does not require motion-entry action")
            return
        if snapshot.is_bright:
            self.trace.append("PLAN NO_ACTION room is bright")
            return

        # Intent only. Product Agent remains the command owner and authorization gate.
        self.last_plan = "\u5f00\u706f"
        self.trace.append("PLAN canonical_text=OPEN_LIGHT")
        self.dispatch(self.last_plan)

    def status_payload(self) -> dict[str, object]:
        snapshot = self.last_snapshot
        return {
            "availability": snapshot.availability.value if snapshot else "UNKNOWN",
            "autonomy": self.state.value,
            "reason": self.reason,
            "resync_count": self.resync_count,
            "last_plan": self.last_plan,
        }


def run_mock_demo() -> list[dict[str, object]]:
    dispatched: list[str] = []
    source = MockEventSource()
    supervisor = AutonomySupervisor(source, dispatched.append)
    supervisor.start()
    states = [supervisor.status_payload()]
    source.set_motion(True)
    states.append(supervisor.status_payload())
    source.set_availability(Availability.STALE)
    states.append(supervisor.status_payload())
    source.set_motion(False)
    source.set_motion(True)
    states.append(supervisor.status_payload())
    source.set_availability(Availability.ONLINE)
    states.append(supervisor.status_payload())
    return states


def main() -> int:
    parser = argparse.ArgumentParser(description="run the safe finals autonomy mock")
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run_mock_demo(), ensure_ascii=False, indent=2))
    if args.trace:
        source = MockEventSource()
        supervisor = AutonomySupervisor(source, lambda text: print(f"DISPATCH {text}"))
        supervisor.start()
        source.set_motion(True)
        source.set_availability(Availability.STALE)
        source.set_availability(Availability.ONLINE)
        for line in supervisor.trace:
            print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
