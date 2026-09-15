from __future__ import annotations

import unittest

from demo.autonomy_supervisor import (
    AutonomyState,
    AutonomySupervisor,
    Availability,
    MockEventSource,
)


class AutonomySupervisorTests(unittest.TestCase):
    def test_dark_motion_dispatches_only_canonical_agent_intent(self) -> None:
        dispatched: list[str] = []
        source = MockEventSource()
        supervisor = AutonomySupervisor(source, dispatched.append)
        supervisor.start()
        source.set_motion(True)
        self.assertEqual(dispatched, ["\u5f00\u706f"])
        self.assertEqual(supervisor.state, AutonomyState.ENABLED)
        self.assertEqual(supervisor.status_payload()["last_plan"], "\u5f00\u706f")

    def test_bright_motion_does_not_dispatch(self) -> None:
        dispatched: list[str] = []
        source = MockEventSource()
        source.set_brightness(True)
        supervisor = AutonomySupervisor(source, dispatched.append)
        supervisor.start()
        source.set_motion(True)
        self.assertEqual(dispatched, [])

    def test_stale_and_offline_suspend_and_block_autonomy(self) -> None:
        for availability in (Availability.STALE, Availability.OFFLINE):
            with self.subTest(availability=availability):
                dispatched: list[str] = []
                source = MockEventSource()
                supervisor = AutonomySupervisor(source, dispatched.append)
                supervisor.start()
                source.set_availability(availability)
                source.set_motion(True)
                self.assertEqual(dispatched, [])
                self.assertEqual(supervisor.state, AutonomyState.SUSPENDED)
                self.assertEqual(supervisor.status_payload()["availability"], availability.value)

    def test_recovery_resyncs_before_autonomy_resumes(self) -> None:
        dispatched: list[str] = []
        source = MockEventSource()
        supervisor = AutonomySupervisor(source, dispatched.append)
        supervisor.start()
        initial_resyncs = supervisor.resync_count
        source.set_availability(Availability.STALE)
        self.assertEqual(supervisor.state, AutonomyState.SUSPENDED)
        source.set_availability(Availability.ONLINE)
        self.assertEqual(supervisor.state, AutonomyState.ENABLED)
        self.assertEqual(supervisor.resync_count, initial_resyncs + 1)
        self.assertIn("VERIFY fresh snapshot resynced before autonomy resume", supervisor.trace)

    def test_stop_unsubscribes(self) -> None:
        dispatched: list[str] = []
        source = MockEventSource()
        supervisor = AutonomySupervisor(source, dispatched.append)
        supervisor.start()
        supervisor.stop()
        source.set_motion(True)
        self.assertEqual(dispatched, [])
        self.assertEqual(supervisor.state, AutonomyState.SUSPENDED)


if __name__ == "__main__":
    unittest.main()
