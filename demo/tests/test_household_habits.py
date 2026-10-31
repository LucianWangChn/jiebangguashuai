"""Multi-device habits use actual storage, independent consent and virtual readback."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from tools.personalization.app import PersonalizationApp
from tools.personalization.domain import AppError
from tools.personalization.household import DEVICES
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore
from tools.personalization.virtual_home import VirtualHome
from tools.personalization.graph import memory_graph
import jsonschema


EXAMPLE='养成一个习惯 每次我回家就打开客厅灯 空调调到26摄氏度 打开音响开始放音乐'


class HouseholdHabitTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=MemoryStore(Path(self.temp.name)/'home.sqlite')
        self.home=VirtualHome(self.store);self.app=PersonalizationApp(self.store,LocalPlanner(),self.home)
        self.user={'id':'habit-a','label':'A','device_ids':[d['device_id'] for d in DEVICES]}
        self.peer={**self.user,'id':'habit-b'};self.index=0

    def tearDown(self):self.temp.cleanup()

    def submit(self,text,user=None,**extra):
        self.index+=1
        return self.app.submit(user or self.user,{'request_id':'habit-'+str(self.index),'session_id':'habit-session-'+str(self.index),'text':text,**extra})

    def approve(self,task,user=None,approved=True):
        return self.app.authorize(user or self.user,{'request_id':task['request_id'],'approved':approved})

    def teach(self):return self.approve(self.submit(EXAMPLE))['memory']

    def test_user_example_creates_new_scene_instead_of_asking_existing_scene(self):
        reading=self.approve(self.submit('记住，阅读时保持开灯，结束后恢复自动。'))['memory']
        task=self.submit(EXAMPLE)
        self.assertEqual(task['status'],'PENDING_CONFIRMATION',task['detail'])
        self.assertEqual(task['kind'],'routine_memory')
        self.assertEqual(task['candidate']['name'],'回家')
        self.assertEqual(task['expected_version'],0)
        self.assertFalse(task['memory'])
        actions={a['device_id']:a['change'] for a in task['candidate']['actions']}
        self.assertEqual(actions,{'virtual-living-light':{'power':'ON'},'virtual-living-ac':{'settings':{'temperature':26},'power':'ON'},'virtual-living-speaker':{'power':'ON','settings':{'mode':'音乐'}}})
        self.assertEqual(self.store.get(self.user['id'],reading['id']),reading)

    def test_save_never_controls_devices_invoke_needs_own_authorization_and_readback(self):
        before=self.home.view(self.user)['devices'];record=self.teach()
        self.assertEqual(self.home.view(self.user)['devices'],before)
        task=self.submit('我回家了')
        self.assertEqual(task['status'],'PENDING_AUTHORIZATION')
        self.assertEqual(task['memory']['id'],record['id'])
        self.assertEqual(self.home.view(self.user)['devices'],before)
        done=self.approve(task);self.assertEqual(done['status'],'SUCCESS')
        self.assertEqual(self.home.appliance('virtual-living-ac')['settings']['temperature'],26)
        self.assertEqual(self.home.appliance('virtual-living-speaker')['settings']['mode'],'音乐')
        self.assertEqual(self.home.appliance('virtual-living-light')['power'],'ON')
        self.assertEqual(self.home.appliance('virtual-living-ac')['power'],'ON')
        self.assertEqual(self.approve(task),done)
        episode=self.store.learning(self.user['id'])['episodes'][0]
        self.assertEqual(episode['scene_name'],'回家');self.assertEqual(len(episode['actions']),3)
        self.assertEqual(episode['provenance']['text'],'我回家了')

    def test_known_arrival_paraphrases_recall_same_confirmed_habit(self):
        self.teach()
        for text in ('回家','我到家啦','今天我回到家了','进入回家场景','按回家习惯来'):
            self.assertEqual(self.submit(text)['status'],'PENDING_AUTHORIZATION',text)

    def test_browser_generated_edit_sentence_updates_existing_routine(self):
        record=self.teach()
        task=self.submit('记住，每次我回家就客厅主灯打开，客厅空调打开并温度调到25摄氏度，客厅环绕音响打开并模式调成音乐')
        self.assertEqual(task['status'],'PENDING_CONFIRMATION',task['detail'])
        self.assertEqual(task['expected_version'],record['version'])
        saved=self.approve(task)['memory']
        self.assertEqual(saved['id'],record['id'])
        self.assertEqual(saved['version'],2)
        self.assertEqual(saved['spec']['actions'][1]['change']['settings']['temperature'],25)

    def test_routine_episode_and_graph_match_public_schema(self):
        record=self.teach();self.approve(self.submit('我回家了'))
        schema=json.loads(Path('book/contracts/personalization.schema.json').read_text(encoding='utf-8'))
        learning=self.store.learning(self.user['id'])
        for value,definition in ((record['spec'],'scene'),(learning,'learning'),(memory_graph([record],learning,[]),'memory_graph')):
            jsonschema.Draft202012Validator({**schema,'$ref':'#/$defs/'+definition}).validate(value)
        invalid=copy.deepcopy(record['spec']);invalid['actions'][0]['change']['power']='AUTO'
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.Draft202012Validator({**schema,'$ref':'#/$defs/scene'}).validate(invalid)

    def test_same_request_retries_return_original_but_changed_source_is_conflict(self):
        self.teach()
        body={'request_id':'retry-routine','session_id':'retry-session','text':'我回家了'}
        first=self.app.submit(self.user,body)
        self.assertEqual(self.app.submit(self.user,body),first)
        with self.assertRaises(AppError):self.app.submit(self.user,{**body,'text':'我到家啦'})

    def test_new_habit_and_execution_are_owner_and_device_scoped(self):
        self.teach();self.assertNotEqual(self.submit('我回家了',self.peer)['status'],'PENDING_AUTHORIZATION')
        limited={**self.peer,'device_ids':['virtual-study-light']}
        task=self.submit(EXAMPLE,limited)
        self.assertEqual(task['status'],'NEEDS_INPUT');self.assertFalse(self.store.list(limited['id']))

    def test_deleted_disabled_and_revised_habits_stop_old_plans(self):
        for operation in ('delete','disable','revise'):
            with self.subTest(operation=operation):
                record=self.teach();task=self.submit('我回家了')
                if operation=='delete':self.store.delete(self.user['id'],record['id'])
                elif operation=='disable':self.store.toggle(self.user['id'],record['id'],False,record['version'])
                else:
                    changed=copy.deepcopy(record['spec']);changed['actions'][1]['change']['settings']['temperature']=25
                    self.store.save(self.user['id'],changed,'TEST',record['version'])
                self.assertNotEqual(self.approve(task)['status'],'SUCCESS')

    def test_hypothesis_quote_unsupported_action_and_ambiguous_room_do_not_save_partial_habits(self):
        for text in ('每次我回家就打开客厅灯然后发送微信','每次我回家就打开空调','每次我回家就不要打开客厅灯','他说“每次我回家就打开客厅灯”'):
            with self.subTest(text=text):
                task=self.submit(text)
                self.assertNotEqual(task['status'],'PENDING_CONFIRMATION',task['detail'])
                self.assertFalse(self.store.list(self.user['id']))

    def test_confirmed_rule_can_freeze_entire_household_routine(self):
        self.teach();task=self.submit('我回家了',conditions={'other_resting':False})
        feedback=self.app.give_feedback(self.user,{'request_id':task['request_id'],'verdict':'reject','reason':'模拟：有人午休时先问','conditions':{'other_resting':True},'propose_rule':True})
        self.store.confirm_rule(self.user['id'],feedback['rule_id'],{'expected_version':1,'approved':True})
        blocked=self.submit('我回家了',conditions={'other_resting':True})
        self.assertEqual(blocked['status'],'NEEDS_INPUT')
        self.assertEqual(self.home.appliance('virtual-living-light')['power'],'OFF')
        allowed=self.submit('我回家了',conditions={'other_resting':False})
        self.assertEqual(allowed['status'],'PENDING_AUTHORIZATION')


if __name__=='__main__':unittest.main()
