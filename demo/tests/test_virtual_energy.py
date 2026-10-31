"""Module tests for the bounded scheduler interpreter, its independent acceptance and the
energy-scheduling flow.

The reference program below is a host-written fixture that must satisfy the frozen task
specification; the stub development object is a local fixture. Passing here proves the
verifier and the wiring, not that any real CodeArts candidate exists.
"""
import copy
import hashlib
import tempfile
import unittest
from pathlib import Path

from tools.personalization.app import PersonalizationApp
from tools.personalization.development import DevelopmentManager
from tools.personalization.domain import AppError, now
from tools.personalization.energy import PureProgram, accept_energy, cases, validate_input, verify_schedule
from tools.personalization.energy_flow import EnergyWorkflow
from tools.personalization.household import DeviceWorkflow
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore
from tools.personalization.virtual_home import VirtualHome
from tools.personalization.household import DEVICES

REFERENCE = '''def plan(request):
    devices = []
    for d in request["devices"]:
        devices.append([-d["priority"], d["deadline"], d["id"], d])
    devices.sort()
    loads = request["base_load"].copy()
    prices = request["prices"]
    quiet = request["quiet_slots"]
    capacity = request["capacity"]
    scheduled = []
    deferred = []
    for item in devices:
        d = item[3]
        best = None
        best_cost = 0
        for start in range(d["earliest"], d["deadline"]):
            end = start + d["duration"]
            if end > d["deadline"]:
                continue
            ok = True
            cost = 0
            for slot in range(start, end):
                if loads[slot] + d["watts"] > capacity:
                    ok = False
                if d["noisy"] and slot in quiet:
                    ok = False
                cost = cost + prices[slot] * d["watts"]
            if ok and (best is None or cost < best_cost):
                best = start
                best_cost = cost
        if best is None:
            deferred.append(d["id"])
        else:
            for slot in range(best, best + d["duration"]):
                loads[slot] = loads[slot] + d["watts"]
            scheduled.append({"id": d["id"], "start": best, "end": best + d["duration"]})
    return {"scheduled": scheduled, "deferred": deferred, "slot_loads": loads}
'''

UNCHEAPEST = REFERENCE.replace('cost < best_cost', 'cost >= best_cost')
SHORTENED = REFERENCE.replace('"end": best + d["duration"]', '"end": best + 1')
DROPPED = REFERENCE.replace('deferred.append(d["id"])', 'pass')
IGNORES_QUIET = REFERENCE.replace('if d["noisy"] and slot in quiet:', 'if False:')
IGNORES_CAPACITY = REFERENCE.replace('if loads[slot] + d["watts"] > capacity:', 'if False:')
DEFERS_EVERYTHING = '''def plan(request):
    deferred = []
    for d in request["devices"]:
        deferred.append(d["id"])
    return {"scheduled": [], "deferred": deferred, "slot_loads": request["base_load"].copy()}
'''
MUTATES_REQUEST = '''def plan(request):
    loads = request["base_load"]
    loads.append(0)
    return {"scheduled": [], "deferred": [], "slot_loads": loads}
'''
EXTRA_KEY = REFERENCE.replace('return {"scheduled"', 'return {"note": 1, "scheduled"')
RETURNS_LIST = REFERENCE.replace('return {"scheduled": scheduled, "deferred": deferred, "slot_loads": loads}', 'return scheduled')


def reference_result(request):
    return verify_schedule(copy.deepcopy(request), PureProgram(REFERENCE).run(copy.deepcopy(request)))


def sample_request():
    return {"capacity": 2200, "base_load": [200, 200, 200, 200], "prices": [8, 2, 2, 6], "quiet_slots": [],
            "devices": [{"id": "washer", "watts": 1000, "duration": 1, "earliest": 0, "deadline": 4, "priority": 5, "noisy": True}]}


class ReferenceAcceptanceTests(unittest.TestCase):
    def test_reference_program_passes_the_frozen_acceptance(self):
        report = accept_energy(REFERENCE)
        self.assertTrue(report["passed"])
        self.assertEqual(report["test_count"], len(cases()))
        self.assertEqual(report["source_sha256"], hashlib.sha256(REFERENCE.encode()).hexdigest())
        self.assertIn("PURE_AST_NO_EXEC_IO", report["checks"])
        self.assertTrue(all(case["passed"] for case in report["cases"]))

    def test_acceptance_covers_the_required_named_behaviours(self):
        names = {name for name, _, _ in cases()}
        for name in ("empty", "cheapest-and-earliest", "quiet-contiguous", "impossible-power", "impossible-quiet",
                     "priority-over-input-order", "deterministic-id-tie", "earliest-bound"):
            self.assertIn(name, names, name)
        self.assertGreaterEqual(len([name for name in names if name.startswith("feasibility-")]), 32)

    def test_acceptance_is_repeatable(self):
        first, second = accept_energy(REFERENCE), accept_energy(REFERENCE)
        self.assertEqual(first, second)

    def test_acceptance_rejects_a_non_cheapest_pick(self):
        with self.assertRaises(AppError):
            accept_energy(UNCHEAPEST)

    def test_acceptance_rejects_a_shortened_run(self):
        with self.assertRaises(AppError):
            accept_energy(SHORTENED)

    def test_acceptance_rejects_a_dropped_device(self):
        with self.assertRaises(AppError):
            accept_energy(DROPPED)

    def test_acceptance_rejects_ignored_quiet_slots(self):
        with self.assertRaises(AppError):
            accept_energy(IGNORES_QUIET)

    def test_acceptance_rejects_an_exceeded_power_budget(self):
        with self.assertRaises(AppError):
            accept_energy(IGNORES_CAPACITY)

    def test_acceptance_rejects_a_defer_everything_shortcut(self):
        with self.assertRaises(AppError):
            accept_energy(DEFERS_EVERYTHING)

    def test_acceptance_rejects_a_request_mutating_program(self):
        with self.assertRaises(AppError):
            accept_energy(MUTATES_REQUEST)

    def test_acceptance_rejects_wrong_output_shape(self):
        for source in (EXTRA_KEY, RETURNS_LIST):
            with self.subTest(source=source[:40]):
                with self.assertRaises(AppError):
                    accept_energy(source)


class InterpreterBoundaryTests(unittest.TestCase):
    EMPTY_REQUEST = {"capacity": 100, "base_load": [0], "prices": [1], "quiet_slots": [], "devices": []}

    def reject(self, source):
        with self.assertRaises(AppError):
            PureProgram(source).run(copy.deepcopy(self.EMPTY_REQUEST))

    def test_only_one_plain_plan_function_is_accepted(self):
        for source in ('import os\ndef plan(request):\n    return {}\n',
                       'def plan(request, extra):\n    return {}\n',
                       'def plan(request: dict):\n    return {}\n',
                       'def other(request):\n    return {}\n',
                       '@staticmethod\ndef plan(request):\n    return {}\n',
                       'def plan(request):\n    return {}\ndef helper():\n    return 1\n',
                       'plan = 1\n',
                       'def plan(request)\n    return {}\n',
                       'def plan(request):\n    raise ValueError()\n'):
            with self.subTest(source=source.splitlines()[0]):
                self.reject(source)

    def test_forbidden_names_calls_and_attributes_are_rejected(self):
        for body in ('    return open("x")', '    return eval("1")', '    return __builtins__', '    return _hidden',
                     '    return request.pop("x")', '    return sorted(request, key=len)', '    return [x for x in request]',
                     '    f = lambda x: x\n    return f', '    s = f"{len(request)}"\n    return s',
                     '    while True:\n        break\n', '    return {**request}'):
            with self.subTest(body=body.splitlines()[0].strip()):
                self.reject('def plan(request):\n' + body + '\n')

    def test_budget_limits_are_enforced(self):
        for body in ('    return range(100000)', '    x = 100000001\n    return x', '    x = "ab" * 4000\n    return x',
                     '    global request\n    return {}'):
            with self.subTest(body=body.splitlines()[0].strip()):
                self.reject('def plan(request):\n' + body + '\n')
        self.reject('def plan(request):\n    return {}\n' + '#' + 'x' * 14000 + '\n')

    def test_reference_interpreter_returns_a_verified_schedule(self):
        result = PureProgram(REFERENCE).run(sample_request())
        self.assertEqual(result["scheduled"], [{"id": "washer", "start": 1, "end": 2}])
        self.assertEqual(result["slot_loads"], [200, 1200, 200, 200])

    def test_reference_interpreter_does_not_mutate_its_input(self):
        request = sample_request()
        original = copy.deepcopy(request)
        PureProgram(REFERENCE).run(request)
        self.assertEqual(request, original)


class ValidateInputTests(unittest.TestCase):
    def test_valid_input_is_accepted(self):
        self.assertEqual(validate_input(sample_request())["capacity"], 2200)

    def test_invalid_inputs_are_rejected(self):
        def broken(**overrides):
            request = sample_request()
            request.update(overrides)
            return request
        for request in (
            broken(capacity=99), broken(capacity=20001), broken(capacity=3600.0),
            broken(base_load=[]), broken(base_load=[200] * 13), broken(base_load=[200, 200, 200]),
            broken(prices=[8, 2, 2]), broken(prices=[8, 2, 2, 0]),
            broken(quiet_slots=[4]), broken(quiet_slots=[-1]), broken(quiet_slots=["0"]),
            broken(devices=[{"id": "washer", "watts": 1000, "duration": 1, "earliest": 0, "deadline": 4, "priority": 5}]),
            broken(devices=[{"id": "washer", "watts": 1000, "duration": 1, "earliest": 0, "deadline": 4, "priority": 5, "noisy": 1}]),
            broken(devices=[{"id": "washer", "watts": 0, "duration": 1, "earliest": 0, "deadline": 4, "priority": 5, "noisy": True}]),
            broken(devices=[{"id": "washer", "watts": 1000, "duration": 0, "earliest": 0, "deadline": 4, "priority": 5, "noisy": True}]),
            broken(devices=[{"id": "washer", "watts": 1000, "duration": 5, "earliest": 0, "deadline": 4, "priority": 5, "noisy": True}]),
            broken(devices=[{"id": "washer", "watts": 1000, "duration": 1, "earliest": 4, "deadline": 4, "priority": 5, "noisy": True}]),
            broken(devices=[{"id": "washer", "watts": 1000, "duration": 1, "earliest": 0, "deadline": 4, "priority": 11, "noisy": True}]),
            broken(devices=[{"id": "washer", "watts": 1000, "duration": 1, "earliest": 0, "deadline": 4, "priority": 5, "noisy": True},
                            {"id": "washer", "watts": 1000, "duration": 1, "earliest": 0, "deadline": 4, "priority": 5, "noisy": True}]),
            {**sample_request(), "extra": 1},
        ):
            with self.subTest(request=str(request)[:70]):
                with self.assertRaises(AppError):
                    validate_input(request)

    def test_device_count_is_bounded(self):
        request = sample_request()
        request["devices"] = [{"id": "d%d" % index, "watts": 100, "duration": 1, "earliest": 0, "deadline": 4,
                               "priority": 5, "noisy": False} for index in range(65)]
        with self.assertRaises(AppError):
            validate_input(request)


class VerifyScheduleTests(unittest.TestCase):
    def setUp(self):
        self.request = sample_request()
        self.result = reference_result(self.request)

    def test_reference_result_is_accepted(self):
        self.assertEqual(verify_schedule(copy.deepcopy(self.request), copy.deepcopy(self.result)), self.result)

    def tamper(self, mutate):
        result = copy.deepcopy(self.result)
        mutate(result)
        with self.assertRaises(AppError):
            verify_schedule(copy.deepcopy(self.request), result)

    def test_structural_tampering_is_rejected(self):
        cases = [
            lambda r: r["scheduled"][0].update({"id": "dryer"}),
            lambda r: r["scheduled"][0].update({"start": 3, "end": 4}),
            lambda r: r["scheduled"][0].update({"end": 3}),
            lambda r: r["slot_loads"].__setitem__(1, 999),
            lambda r: r["scheduled"].clear(),
            lambda r: r.update({"extra": 1}),
            lambda r: r.__setitem__("slot_loads", "x"),
        ]
        for mutate in cases:
            with self.subTest(mutate=mutate):
                self.tamper(mutate)

    def test_over_capacity_and_quiet_violations_are_rejected(self):
        request = sample_request()
        request["capacity"] = 1100
        with self.assertRaises(AppError):
            verify_schedule(request, {"scheduled": [{"id": "washer", "start": 0, "end": 1}], "deferred": [], "slot_loads": [1200, 200, 200, 200]})
        quiet = sample_request()
        quiet["quiet_slots"] = [1]
        with self.assertRaises(AppError):
            verify_schedule(quiet, {"scheduled": [{"id": "washer", "start": 1, "end": 2}], "deferred": [], "slot_loads": [200, 1200, 200, 200]})


class EnergyHarness(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = MemoryStore(self.root / "memory.sqlite")
        self.home = VirtualHome(self.store)
        self.app = PersonalizationApp(self.store, LocalPlanner(), self.home)
        self.manager = DevelopmentManager(self.store, self.root, self.home)
        self.devices = DeviceWorkflow(self.app, self.home, self.manager)
        self.energy = EnergyWorkflow(self.app, self.home, self.manager, self.devices)
        self.identity = {"id": "virtual-a", "label": "测试住户A", "device_ids": [definition["device_id"] for definition in DEVICES]}

    def tearDown(self):
        self.temp.cleanup()

    def slot_body(self, request_id, slot, session="s"):
        return {"request_id": request_id, "session_id": session, "slot": slot}


class ReferenceProgramStub:
    """Local fixture standing in for an accepted candidate; it reuses the reference program."""

    def __init__(self, active=True):
        self.active_value = active
        self.calls = []

    def active(self, capability):
        return {"source_job_id": "fixture-energy-job", "source_sha256": hashlib.sha256(REFERENCE.encode()).hexdigest(), "id": capability} if self.active_value else None

    def energy(self, request):
        if not self.active_value:
            raise AppError("用电调度器尚未接入，请先完成码道开发与独立验收。", 409, "CAPABILITY_MISSING")
        self.calls.append(copy.deepcopy(request))
        return {"schedule": reference_result(request), "source_job_id": "fixture-energy-job",
                "source_sha256": hashlib.sha256(REFERENCE.encode()).hexdigest()}


class EnergyFlowTests(EnergyHarness):
    def preview_body(self, request_id="energy-1"):
        return {"request_id": request_id, "capacity": 3600, "prices": [9, 8, 3, 2, 4, 8], "quiet_slots": [0, 1],
                "devices": [{"id": "virtual-laundry-washer", "duration": 2, "earliest": 0, "deadline": 6, "priority": 5},
                            {"id": "virtual-laundry-dryer", "duration": 2, "earliest": 0, "deadline": 6, "priority": 5}]}

    def test_template_only_offers_movable_loads_in_scope(self):
        template = self.energy.template(self.identity)
        kinds = {DEVICES_BY_ID[device["id"]]["kind"] for device in template["devices"]}
        self.assertTrue(kinds <= {"washer", "dryer", "dishwasher", "vacuum", "charger", "heater"})
        self.assertTrue(all(device["watts"] > 0 and device["deadline"] == 6 for device in template["devices"]))
        self.assertIn("演示输入", template["notice"])

    def test_preview_without_an_accepted_candidate_is_refused(self):
        stub = ReferenceProgramStub(active=False)
        flow = EnergyWorkflow(self.app, self.home, stub, self.devices)
        with self.assertRaises(AppError) as caught:
            flow.preview(self.identity, self.preview_body())
        self.assertEqual(caught.exception.code, "CAPABILITY_MISSING")
        self.assertEqual(stub.calls, [])

    def test_the_real_manager_refuses_energy_work_until_a_candidate_is_activated(self):
        with self.assertRaises(AppError) as caught:
            self.manager.energy(sample_request())
        self.assertEqual(caught.exception.code, "CAPABILITY_MISSING")
        with self.assertRaises(AppError) as caught:
            self.energy.preview(self.identity, self.preview_body())
        self.assertEqual(caught.exception.code, "CAPABILITY_MISSING")

    def test_preview_is_a_plan_only_preview_that_changes_no_device(self):
        stub = ReferenceProgramStub()
        flow = EnergyWorkflow(self.app, self.home, stub, self.devices)
        plan = flow.preview(self.identity, self.preview_body())
        self.assertEqual(plan["source"], "SIMULATED")
        self.assertEqual(plan["completed_slot"], -1)
        self.assertIn("尚未改变设备", plan["notice"])
        self.assertTrue(plan["schedule"]["scheduled"])
        self.assertTrue(all(self.home.appliance(device_id)["power"] == "OFF" for device_id in ("virtual-laundry-washer", "virtual-laundry-dryer")))
        self.assertEqual(len(stub.calls), 1)

    def test_preview_is_idempotent_and_rejects_a_changed_body_with_the_same_id(self):
        stub = ReferenceProgramStub()
        flow = EnergyWorkflow(self.app, self.home, stub, self.devices)
        first = flow.preview(self.identity, self.preview_body())
        self.assertEqual(flow.preview(self.identity, self.preview_body()), first)
        changed = self.preview_body()
        changed["prices"] = [1, 1, 1, 1, 1, 1]
        with self.assertRaises(AppError) as caught:
            flow.preview(self.identity, changed)
        self.assertEqual(caught.exception.code, "CONFLICT")

    def test_preview_rejects_protected_or_unregistered_devices(self):
        stub = ReferenceProgramStub()
        flow = EnergyWorkflow(self.app, self.home, stub, self.devices)
        for device in ("virtual-kitchen-fridge", "virtual-living-tv"):
            with self.subTest(device=device):
                body = self.preview_body()
                body["devices"] = [{"id": device, "duration": 1, "earliest": 0, "deadline": 6, "priority": 5}]
                with self.assertRaises(AppError):
                    flow.preview(self.identity, body)

    def test_slots_advance_in_order_and_need_their_own_authorization(self):
        stub = ReferenceProgramStub()
        flow = EnergyWorkflow(self.app, self.home, stub, self.devices)
        plan = flow.preview(self.identity, self.preview_body())
        with self.assertRaises(AppError):
            flow.slot(self.identity, plan["id"], self.slot_body("slot-2", 2))
        task = flow.slot(self.identity, plan["id"], self.slot_body("slot-0", 0))
        self.assertEqual(task["status"], "PENDING_AUTHORIZATION")
        self.assertEqual(task["kind"], "appliance_action")
        self.assertEqual(flow.get(self.identity["id"], plan["id"])["pending_request"], "slot-0")
        with self.assertRaises(AppError) as caught:
            flow.slot(self.identity, plan["id"], self.slot_body("slot-1", 1))
        self.assertEqual(caught.exception.code, "PENDING_SLOT")
        done = self.devices.authorize(self.identity, {"request_id": "slot-0", "approved": True})
        self.assertEqual(done["outcome"], "VerifiedVirtualState")
        second = flow.slot(self.identity, plan["id"], self.slot_body("slot-1", 1))
        self.assertEqual(second["status"], "PENDING_AUTHORIZATION")
        self.assertEqual(flow.get(self.identity["id"], plan["id"])["completed_slot"], 0)

    def test_expired_or_stale_plans_stop_slot_execution(self):
        stub = ReferenceProgramStub()
        flow = EnergyWorkflow(self.app, self.home, stub, self.devices)
        plan = flow.preview(self.identity, self.preview_body())
        flow.save(self.identity["id"], {**plan, "expires_at": now() - 1})
        with self.assertRaises(AppError):
            flow.slot(self.identity, plan["id"], self.slot_body("slot-expired", 0))
        plan = flow.preview(self.identity, self.preview_body("energy-2"))
        self.home.apply_batch("outside-energy", self.identity["id"], [{"device_id": "virtual-laundry-washer", "change": {"power": "ON"}}])
        with self.assertRaises(AppError) as caught:
            flow.slot(self.identity, plan["id"], self.slot_body("slot-stale", 0))
        self.assertEqual(caught.exception.code, "STALE_STATE")

    def test_plans_are_owner_scoped(self):
        stub = ReferenceProgramStub()
        flow = EnergyWorkflow(self.app, self.home, stub, self.devices)
        plan = flow.preview(self.identity, self.preview_body())
        with self.assertRaises(AppError) as caught:
            flow.get("virtual-b", plan["id"])
        self.assertEqual(caught.exception.code, "NOT_FOUND")


DEVICES_BY_ID = {definition["device_id"]: definition for definition in DEVICES}


if __name__ == "__main__":
    unittest.main()
