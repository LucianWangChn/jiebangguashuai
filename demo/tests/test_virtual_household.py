"""Module tests for the typed household catalog, batch execution and scene rules.

These modules were written during the paused expansion round and previously had no dedicated
coverage. This is host-owned acceptance of the local software household; it says nothing
about a real scheduler candidate or any physical or cloud behaviour.
"""
import json
import tempfile
import unittest
from pathlib import Path

from tools.personalization.app import PersonalizationApp
from tools.personalization.domain import AppError, now
from tools.personalization.household import (
    CATALOG,
    DEVICES,
    FIELD_NAMES,
    KINDS,
    SPACES,
    DeviceWorkflow,
    initial,
    validate_change,
)
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore
from tools.personalization.virtual_home import VirtualHome

ALL_IDS = [definition["device_id"] for definition in DEVICES]
PROTECTED_KINDS = {"fridge", "freezer", "sensor", "alarm", "leak", "lock", "camera"}
LEGACY_LIGHTS = {"virtual-living-light", "virtual-study-light", "virtual-bedroom-light", "virtual-kitchen-light"}
SCENES = ("回家模式", "离家模式", "睡眠模式", "影院模式", "清洁模式")


class CatalogTests(unittest.TestCase):
    def test_catalog_covers_the_agreed_household_target(self):
        self.assertEqual(len(SPACES), 10)
        self.assertEqual(len(DEVICES), 30)
        self.assertEqual(len(CATALOG), len(DEVICES))
        self.assertEqual([name for _, name in SPACES], ["客厅", "书房", "主卧", "次卧", "厨房", "卫浴", "洗衣房", "阳台", "玄关", "车库"])

    def test_every_device_declares_room_kind_power_and_typed_fields(self):
        spaces = {room_id for room_id, _ in SPACES}
        for definition in DEVICES:
            with self.subTest(device=definition["device_id"]):
                self.assertIn(definition["room_id"], spaces)
                self.assertIn(definition["kind"], KINDS)
                self.assertIsInstance(definition["watts"], int)
                self.assertGreater(definition["watts"], 0)
                self.assertEqual(set(definition["defaults"]), set(definition["fields"]))
                for key, spec in definition["fields"].items():
                    self.assertIn(key, FIELD_NAMES)
                    if spec["type"] == "number":
                        self.assertLess(spec["min"], spec["max"])
                    else:
                        self.assertEqual(spec["type"], "enum")
                        self.assertTrue(spec["options"])

    def test_every_declared_default_setting_passes_the_change_validator(self):
        for definition in DEVICES:
            if not definition["fields"]:
                continue
            with self.subTest(device=definition["device_id"]):
                change = {"settings": dict(definition["defaults"])}
                self.assertEqual(validate_change(definition, change), change)

    def test_active_catalog_uses_supported_kinds(self):
        self.assertLessEqual({definition["kind"] for definition in DEVICES}, set(KINDS))
        self.assertEqual({definition["room_id"] for definition in DEVICES}, {room_id for room_id,_ in SPACES})

    def test_protected_and_noisy_devices_follow_the_declared_kinds(self):
        protected = {definition["device_id"] for definition in DEVICES if definition["protected"]}
        self.assertEqual(protected, {definition["device_id"] for definition in DEVICES if definition["kind"] in PROTECTED_KINDS})
        self.assertEqual(len(protected), 4)
        self.assertIn("virtual-kitchen-fridge", protected)
        self.assertIn("virtual-entry-lock", protected)
        self.assertIn("virtual-entry-alarm", protected)
        self.assertTrue(all(definition["noisy"] for definition in DEVICES if definition["kind"] == "washer"))
        self.assertFalse(any(definition["noisy"] for definition in DEVICES if definition["kind"] == "fridge"))

    def test_the_four_legacy_light_ids_survive_the_expansion(self):
        self.assertEqual({definition["device_id"] for definition in DEVICES if definition["legacy"]}, LEGACY_LIGHTS)


class ValidateChangeTests(unittest.TestCase):
    def setUp(self):
        self.ac = CATALOG["virtual-living-ac"]
        self.socket = CATALOG["virtual-garage-socket"]

    def test_power_is_accepted(self):
        self.assertEqual(validate_change(self.ac, {"power": "ON"}), {"power": "ON"})

    def test_boundary_settings_are_accepted(self):
        for value in (16, 30):
            self.assertEqual(validate_change(self.ac, {"settings": {"temperature": value}}), {"settings": {"temperature": value}})

    def test_out_of_range_or_wrongly_typed_settings_are_rejected(self):
        for value in (15, 31, 26.0, True, "26", None):
            with self.subTest(value=value):
                with self.assertRaises(AppError):
                    validate_change(self.ac, {"settings": {"temperature": value}})

    def test_unknown_parameter_is_rejected(self):
        with self.assertRaises(AppError):
            validate_change(self.ac, {"settings": {"brightness": 10}})
        with self.assertRaises(AppError):
            validate_change(self.socket, {"settings": {"brightness": 10}})

    def test_unknown_mode_is_rejected(self):
        with self.assertRaises(AppError):
            validate_change(self.ac, {"settings": {"mode": "睡眠"}})

    def test_invalid_shape_is_rejected(self):
        for change in ({}, {"power": "AUTO"}, {"brightness": 10}, {"settings": []}, {"power": "ON", "extra": 1}):
            with self.subTest(change=change):
                with self.assertRaises(AppError):
                    validate_change(self.ac, change)


class InitialStateTests(unittest.TestCase):
    def test_initial_state_keeps_protected_devices_on_and_others_off(self):
        for definition in DEVICES:
            state = initial(definition)
            with self.subTest(device=definition["device_id"]):
                self.assertEqual(state["power"], "ON" if definition["protected"] else "OFF")
                self.assertTrue(state["online"])
                self.assertEqual(state["seq"], 0)
                self.assertEqual(state["source"], "SIMULATED")

    def test_initial_settings_are_a_copy_of_the_declared_defaults(self):
        definition = CATALOG["virtual-living-ac"]
        state = initial(definition)
        state["settings"]["temperature"] = 99
        self.assertEqual(definition["defaults"]["temperature"], 26)


class HouseholdHarness(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = MemoryStore(self.root / "memory.sqlite")
        self.home = VirtualHome(self.store)
        self.app = PersonalizationApp(self.store, LocalPlanner(), self.home)
        self.flow = DeviceWorkflow(self.app, self.home, None)
        self.identity = {"id": "virtual-a", "label": "测试住户A", "device_ids": list(ALL_IDS)}
        self.peer = {**self.identity, "id": "virtual-b", "label": "测试住户B"}
        self.ac_id = "virtual-living-ac"

    def tearDown(self):
        self.temp.cleanup()

    def set_appliance(self, device_id, **values):
        with self.store.db() as db:
            row = db.execute("SELECT data FROM virtual_appliances WHERE id=?", (device_id,)).fetchone()
            value = json.loads(row[0])
            value.update(values)
            db.execute("UPDATE virtual_appliances SET data=? WHERE id=?", (json.dumps(value, ensure_ascii=False), device_id))
        return value

    def plan(self, actions, request_id="plan-1", **extra):
        return self.flow.plan(self.identity, {"request_id": request_id, "session_id": "s", "actions": actions, **extra})

    def authorize(self, request_id="plan-1", approved=True, identity=None):
        return self.flow.authorize(identity or self.identity, {"request_id": request_id, "approved": approved})


class BatchExecutionTests(HouseholdHarness):
    def test_batch_updates_every_device_and_reads_back(self):
        result = self.home.apply_batch("batch-1", self.identity["id"], [
            {"device_id": self.ac_id, "change": {"power": "ON", "settings": {"temperature": 22}}},
            {"device_id": "virtual-kitchen-hood", "change": {"power": "ON"}},
        ])
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(len(result["devices"]), 2)
        self.assertEqual(self.home.appliance(self.ac_id)["settings"]["temperature"], 22)
        self.assertEqual(self.home.appliance("virtual-kitchen-hood")["power"], "ON")

    def test_repeated_request_id_returns_the_receipt_without_reapplying(self):
        actions = [{"device_id": self.ac_id, "change": {"power": "ON"}}]
        first = self.home.apply_batch("batch-2", self.identity["id"], actions)
        seq = self.home.appliance(self.ac_id)["seq"]
        again = self.home.apply_batch("batch-2", self.identity["id"], actions)
        self.assertEqual(again, first)
        self.assertEqual(self.home.appliance(self.ac_id)["seq"], seq)

    def test_reusing_a_request_id_for_other_actions_is_a_conflict(self):
        self.home.apply_batch("batch-3", self.identity["id"], [{"device_id": self.ac_id, "change": {"power": "ON"}}])
        with self.assertRaises(AppError) as caught:
            self.home.apply_batch("batch-3", self.identity["id"], [{"device_id": self.ac_id, "change": {"power": "OFF"}}])
        self.assertEqual(caught.exception.code, "REQUEST_ID_CONFLICT")

    def test_unknown_device_is_rejected(self):
        with self.assertRaises(AppError) as caught:
            self.home.appliance("virtual-attic-sauna")
        self.assertEqual(caught.exception.code, "NOT_FOUND")

    def test_out_of_range_batch_action_is_rejected_before_any_write(self):
        with self.assertRaises(AppError):
            self.home.apply_batch("batch-4", self.identity["id"], [{"device_id": self.ac_id, "change": {"settings": {"temperature": 99}}}])
        self.assertEqual(self.home.appliance(self.ac_id)["power"], "OFF")
        self.assertEqual(self.home.appliance(self.ac_id)["settings"]["temperature"], 26)

    def test_offline_device_blocks_the_whole_batch_atomically(self):
        self.set_appliance("virtual-kitchen-oven", online=False)
        with self.assertRaises(AppError) as caught:
            self.home.apply_batch("batch-5", self.identity["id"], [
                {"device_id": self.ac_id, "change": {"power": "ON"}},
                {"device_id": "virtual-kitchen-oven", "change": {"power": "ON"}},
            ])
        self.assertEqual(caught.exception.code, "VIRTUAL_OFFLINE")
        self.assertEqual(self.home.appliance(self.ac_id)["power"], "OFF")

    def test_legacy_light_keeps_mirroring_the_appliance_row(self):
        self.home.apply_batch("batch-6", self.identity["id"], [{"device_id": "virtual-living-light", "change": {"power": "ON", "settings": {"brightness": 70}}}])
        self.assertEqual(self.home.state("virtual-living-light")["brightness"], 70)
        appliance = self.home.appliance("virtual-living-light")
        self.assertEqual((appliance["power"], appliance["settings"]["brightness"]), ("ON", 70))

    def test_view_is_scoped_to_the_identity_device_range(self):
        full = self.home.view(self.identity)
        self.assertEqual((len(full["rooms"]), len(full["spaces"]), len(full["devices"])), (4, 10, 30))
        self.assertTrue(all(device["source"] == "SIMULATED" and device["online"] for device in full["devices"]))
        narrow = self.home.view({**self.identity, "device_ids": ["virtual-living-light"]})
        self.assertEqual((len(narrow["rooms"]), len(narrow["spaces"]), len(narrow["devices"])), (1, 1, 1))
        empty = self.home.view({**self.identity, "device_ids": []})
        self.assertEqual((len(empty["spaces"]), len(empty["devices"]), empty["capabilities"]), (0, 0, []))


class DeviceWorkflowTests(HouseholdHarness):
    def test_retired_device_rows_are_preserved_but_not_exposed(self):
        retired='virtual-kitchen-hob'
        value={'device_id':retired,'power':'ON','settings':{'level':3},'online':True,'seq':4,'source':'SIMULATED'}
        with self.store.db() as db:
            db.execute('INSERT INTO virtual_appliances VALUES (?,?)',(retired,json.dumps(value)))
        old_identity={**self.identity,'device_ids':self.identity['device_ids']+[retired]}
        self.assertEqual(len(self.home.view(old_identity)['devices']),30)
        self.assertNotIn(retired,[d['device_id'] for d in self.home.view(old_identity)['devices']])
        with self.assertRaises(AppError):
            self.home.appliance(retired)
        with self.store.db() as db:
            self.assertEqual(json.loads(db.execute('SELECT data FROM virtual_appliances WHERE id=?',(retired,)).fetchone()[0]),value)

    def test_pending_action_for_retired_device_stops_before_execution(self):
        task=self.plan([{'device_id':self.ac_id,'change':{'power':'ON'}}])
        task['actions'][0]['device_id']='virtual-kitchen-hob'
        self.store.put_task(self.identity['id'],task)
        result=self.authorize()
        self.assertEqual(result['status'],'NEEDS_INPUT')
        self.assertEqual(result['outcome'],'DeviceRetired')
        self.assertEqual(self.home.appliance(self.ac_id)['power'],'OFF')

    def test_category_alias_and_explicit_room_resolve_speaker(self):
        task=self.flow.natural(self.identity,{'request_id':'spoken-speaker','text':'打开客厅音响。','session_id':'speech'})
        self.assertEqual(task['status'],'PENDING_AUTHORIZATION')
        self.assertEqual(task['actions'],[{'device_id':'virtual-living-speaker','change':{'power':'ON'}}])
        self.assertEqual(self.home.appliance('virtual-living-speaker')['power'],'OFF')
        self.assertEqual(self.authorize('spoken-speaker')['status'],'SUCCESS')

    def test_negative_question_hypothesis_and_quote_do_not_plan_appliance(self):
        for text in ('不要打开客厅空调。','别启动客厅空调。','能不能打开客厅空调？','如果打开客厅空调会怎样？','他说“打开客厅空调”。'):
            with self.subTest(text=text):
                self.assertIsNone(self.flow.natural(self.identity,{'request_id':'not-an-action','text':text}))
        self.assertEqual(self.home.appliance('virtual-living-ac')['power'],'OFF')

    def test_scene_chip_sentence_reaches_batch_plan(self):
        task=self.flow.natural(self.identity,{'request_id':'spoken-scene','text':'回家模式，帮我准备一下。','session_id':'speech'})
        self.assertEqual(task['status'],'PENDING_AUTHORIZATION')
        self.assertGreater(len(task['actions']),1)
        self.assertTrue(all(a['device_id'].startswith('virtual-living-') for a in task['actions']))

    def test_plan_requires_authorization_and_changes_nothing(self):
        task = self.plan([{"device_id": self.ac_id, "change": {"power": "ON"}}])
        self.assertEqual(task["status"], "PENDING_AUTHORIZATION")
        self.assertEqual(task["source"], "SIMULATED")
        self.assertEqual(task["execution_mode"], "virtual_home")
        self.assertEqual(self.home.appliance(self.ac_id)["power"], "OFF")

    def test_authorized_plan_executes_and_reads_back_every_device(self):
        task = self.plan([{"device_id": self.ac_id, "change": {"power": "ON", "settings": {"temperature": 24}}},
                          {"device_id": "virtual-bath-heater", "change": {"power": "ON"}}])
        done = self.authorize()
        self.assertEqual(done["status"], "SUCCESS")
        self.assertEqual(done["outcome"], "VerifiedVirtualState")
        self.assertEqual(len(done["readback"]["devices"]), 2)
        self.assertEqual(self.home.appliance(self.ac_id)["settings"]["temperature"], 24)

    def test_authorization_requires_an_explicit_boolean(self):
        self.plan([{"device_id": self.ac_id, "change": {"power": "ON"}}])
        for body in ({"request_id": "plan-1"}, {"request_id": "plan-1", "approved": "yes"}, {"request_id": "plan-1", "approved": 1, "extra": 1}):
            with self.subTest(body=body):
                with self.assertRaises(AppError):
                    self.flow.authorize(self.identity, body)

    def test_plan_rejects_duplicate_unregistered_and_malformed_actions(self):
        for actions in (
            [{"device_id": self.ac_id, "change": {"power": "ON"}}, {"device_id": self.ac_id, "change": {"power": "OFF"}}],
            [{"device_id": "virtual-attic-sauna", "change": {"power": "ON"}}],
            [{"device_id": self.ac_id, "change": {}}],
            [{"device_id": self.ac_id, "power": "ON"}],
            [],
        ):
            with self.subTest(actions=actions):
                with self.assertRaises(AppError):
                    self.plan(actions)

    def test_plan_rejects_unknown_body_fields(self):
        with self.assertRaises(AppError):
            self.plan([{"device_id": self.ac_id, "change": {"power": "ON"}}], energy_proof="x", extra=1)

    def test_one_plan_can_address_every_registered_device(self):
        actions = [{"device_id": device_id, "change": {"power": "ON"}} for device_id in ALL_IDS if not CATALOG[device_id]["protected"]]
        task = self.plan(actions, request_id="plan-all")
        self.assertEqual(task["status"], "PENDING_AUTHORIZATION")
        self.assertEqual(len(task["actions"]), len(actions))
        self.assertEqual(self.authorize("plan-all")["outcome"], "VerifiedVirtualState")

    def test_state_changed_after_planning_is_not_executed(self):
        self.plan([{"device_id": self.ac_id, "change": {"power": "ON", "settings": {"temperature": 20}}}])
        self.home.apply_batch("outside-1", self.identity["id"], [{"device_id": self.ac_id, "change": {"settings": {"temperature": 28}}}])
        task = self.authorize()
        self.assertEqual((task["status"], task["outcome"]), ("NEEDS_INPUT", "StaleState"))
        self.assertEqual(self.home.appliance(self.ac_id)["settings"]["temperature"], 28)

    def test_expired_plan_is_not_executed(self):
        task = self.plan([{"device_id": self.ac_id, "change": {"power": "ON"}}])
        self.store.put_task(self.identity["id"], {**task, "expires_at": now() - 1})
        expired = self.authorize()
        self.assertEqual((expired["status"], expired["outcome"]), ("NEEDS_INPUT", "Expired"))
        self.assertEqual(self.home.appliance(self.ac_id)["power"], "OFF")

    def test_denied_authorization_leaves_state_unchanged(self):
        self.plan([{"device_id": self.ac_id, "change": {"power": "ON"}}])
        denied = self.authorize(approved=False)
        self.assertEqual((denied["status"], denied["outcome"]), ("DENIED", "Cancelled"))
        self.assertEqual(self.home.appliance(self.ac_id)["power"], "OFF")

    def test_conflicting_reauthorization_is_refused(self):
        self.plan([{"device_id": self.ac_id, "change": {"power": "ON"}}])
        self.authorize(approved=False)
        with self.assertRaises(AppError) as caught:
            self.authorize(approved=True)
        self.assertEqual(caught.exception.code, "CONFLICT")

    def test_plan_with_an_offline_device_cannot_be_authorized(self):
        self.set_appliance("virtual-study-desk", online=False)
        task = self.plan([{"device_id": "virtual-study-desk", "change": {"settings": {"height": 110}}}])
        self.assertEqual((task["status"], task["outcome"]), ("NEEDS_INPUT", "VIRTUAL_OFFLINE"))
        with self.assertRaises(AppError) as caught:
            self.authorize()
        self.assertEqual(caught.exception.code, "NOT_READY")

    def test_tasks_are_owner_scoped(self):
        self.plan([{"device_id": self.ac_id, "change": {"power": "ON"}}])
        with self.assertRaises(AppError) as caught:
            self.flow.authorize(self.peer, {"request_id": "plan-1", "approved": True})
        self.assertEqual(caught.exception.code, "NOT_FOUND")


class SceneTests(HouseholdHarness):
    def actions_for(self, name):
        return self.flow.preset(self.identity, name)

    def execute(self, name, request_id):
        return self.authorize(self.plan(self.actions_for(name), request_id=request_id, label=name)["request_id"], identity=self.identity)

    def test_every_scene_stays_inside_the_catalog_and_the_device_range(self):
        for name in SCENES:
            with self.subTest(scene=name):
                actions = self.actions_for(name)
                self.assertTrue(actions)
                self.assertLessEqual(len(actions), 96)
                for action in actions:
                    self.assertIn(action["device_id"], CATALOG)
                    validate_change(CATALOG[action["device_id"]], action["change"])

    def test_away_scene_turns_off_non_protected_devices_only(self):
        actions = self.actions_for("离家模式")
        targets = {action["device_id"] for action in actions}
        self.assertTrue(all(action["change"] == {"power": "OFF"} for action in actions))
        self.assertFalse(targets & {definition["device_id"] for definition in DEVICES if definition["protected"]})
        self.assertEqual(targets, {definition["device_id"] for definition in DEVICES if not definition["protected"]})

    def test_away_scene_keeps_fridge_lock_and_alarm_untouched_end_to_end(self):
        self.home.apply_batch("prep-1", self.identity["id"], [{"device_id": "virtual-kitchen-fridge", "change": {"power": "OFF"}}])
        before = {device_id: self.home.appliance(device_id) for device_id in ("virtual-kitchen-fridge", "virtual-entry-lock", "virtual-entry-alarm")}
        self.home.apply_batch("prep-2", self.identity["id"], [{"device_id": self.ac_id, "change": {"power": "ON"}}])
        done = self.execute("离家模式", "scene-away")
        self.assertEqual(done["outcome"], "VerifiedVirtualState")
        for device_id, state in before.items():
            self.assertEqual(self.home.appliance(device_id)["seq"], state["seq"])
        self.assertEqual(self.home.appliance(self.ac_id)["power"], "OFF")
        # The explicit preparation was the only change to the fridge; the scene did not touch it again.
        self.assertEqual(self.home.appliance("virtual-kitchen-fridge")["power"], "OFF")
        self.assertEqual(self.home.appliance("virtual-entry-lock")["power"], "ON")

    def test_home_scene_prepares_the_living_room(self):
        self.execute("回家模式", "scene-home")
        self.assertEqual(self.home.appliance("virtual-living-light")["power"], "ON")
        self.assertEqual(self.home.appliance("virtual-living-purifier")["power"], "ON")
        air = self.home.appliance(self.ac_id)
        self.assertEqual((air["power"], air["settings"]["temperature"]), ("ON", 26))

    def test_sleep_scene_quiets_media_and_prepares_the_bedroom(self):
        self.home.apply_batch("prep-3", self.identity["id"], [{"device_id": "virtual-bedroom-speaker", "change": {"power": "ON"}}])
        self.execute("睡眠模式", "scene-sleep")
        self.assertEqual(self.home.appliance("virtual-bedroom-speaker")["power"], "OFF")
        self.assertEqual(self.home.appliance("virtual-bedroom-ac")["settings"]["fan"], "低")
        self.assertEqual(self.home.appliance("virtual-bedroom-curtain")["settings"]["position"], 0)

    def test_cinema_and_cleaning_scenes_are_specific(self):
        self.execute("影院模式", "scene-cinema")
        self.assertEqual(self.home.appliance("virtual-living-tv")["power"], "ON")
        self.assertEqual(self.home.appliance("virtual-living-curtain")["settings"]["position"], 0)
        self.assertEqual(self.home.appliance("virtual-living-light")["settings"]["brightness"], 15)
        self.execute("清洁模式", "scene-clean")
        self.assertEqual(self.home.appliance("virtual-living-vacuum")["settings"]["mode"], "清扫")

    def test_spoken_scene_names_are_not_direct_device_actions(self):
        task = self.flow.natural(self.identity, {"request_id": "natural-1", "session_id": "s", "text": "离家模式"})
        self.assertEqual(task["status"], "PENDING_AUTHORIZATION")
        self.assertEqual(task["kind"], "appliance_action")
        self.assertEqual(len(task["actions"]) > 1, True)

    def test_spoken_single_device_requests_resolve_to_typed_changes(self):
        task = self.flow.natural(self.identity, {"request_id": "natural-2", "session_id": "s", "text": "客厅氛围灯亮度调到30"})
        self.assertEqual(task["actions"], [{"device_id": "virtual-living-light-2", "change": {"settings": {"brightness": 30}}}])
        self.assertIsNone(self.flow.natural(self.identity, {"request_id": "natural-3", "session_id": "s", "text": "卧室床头灯亮度调到30"}))

    def test_hypothetical_or_negated_speech_is_left_to_the_planner(self):
        for text in ("如果开空调呢", "不要开空调", "为什么开空调", "记住以后开空调"):
            with self.subTest(text=text):
                self.assertIsNone(self.flow.natural(self.identity, {"request_id": "natural-4", "session_id": "s", "text": text}))


if __name__ == "__main__":
    unittest.main()
