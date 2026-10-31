"""Software-only integration. Candidate receipts below are isolated test fixtures."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.personalization.app import PersonalizationApp
from tools.personalization.domain import AppError
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore
from tools.personalization.virtual_home import VirtualHome, HomeWorkflow, ROOMS
from tools.personalization.development import DevelopmentManager, accept_candidate, apply_source, validate_source


SOURCE = 'def apply(state, value):\n    return {"power": state["power"], "control_mode": state["control_mode"], "brightness": value}\n'


class VirtualHomeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = MemoryStore(self.root / 'memory.sqlite')
        self.home = VirtualHome(self.store)
        self.app = PersonalizationApp(self.store, LocalPlanner(), self.home)
        self.manager = DevelopmentManager(self.store, self.root, self.home)
        self.flow = HomeWorkflow(self.app, self.home, self.manager)
        self.device = ROOMS[1]['device_id']
        self.identity = {'id':'virtual-a','label':'测试住户A','device_ids':[r['device_id'] for r in ROOMS]}
        self.peer = {**self.identity,'id':'virtual-b','label':'测试住户B'}

    def tearDown(self):
        self.temp.cleanup()

    def submit(self, text='开灯', request_id='task-1', **extra):
        return self.flow.submit(self.identity, {'request_id':request_id,'session_id':'test-session','text':text,'device_id':self.device,**extra})

    def authorize(self, task, approved=True):
        return self.flow.authorize(self.identity, {'request_id':task['request_id'],'approved':approved})

    def install_fixture(self):
        job = {'id':'fixture-job','status':'READY_FOR_ACTIVATION','source':'CODEARTS_LIVE','source_sha256':validate_source(SOURCE)['source_sha256'],
               'session_id':'fixture-session','label':'TEST FIXTURE','created_at':0,'events':[]}
        directory=self.root/'.local/virtual-development/fixture-job'
        (directory/'source').mkdir(parents=True)
        # Byte-faithful fixture: the contract binds the candidate to the exact bytes of the last real completed write.
        (directory/'source/capability.py').write_bytes(SOURCE.encode('utf-8'))
        (directory/'receipt.json').write_text(json.dumps({'source':'CODEARTS_LIVE','session_id':'fixture-session',
            'tools_verified':True,'scope_verified':True,'cli_exit_code':0,'export_exit_code':0,'source_sha256':job['source_sha256']}))
        self.manager._save(self.identity['id'],job)
        self.manager.activate(self.identity,job['id'],{'approved':True})

    def test_interpreter_uses_validated_generated_expression(self):
        source='def apply(state,value): return {"brightness":value,"control_mode":state["control_mode"],"power":state["power"]}\n'
        initial={"power":"OFF","control_mode":"AUTO","brightness":37}
        result=apply_source(source,initial,60)
        self.assertEqual(list(result),["brightness","control_mode","power"])
        self.assertEqual(result,{"brightness":60,"control_mode":"AUTO","power":"OFF"})
        self.assertEqual(initial["brightness"],37)

    def test_household_state_is_explicit_and_persistent(self):
        self.assertEqual(self.home.view(self.identity)['source'],'SIMULATED')
        self.home.execute('child',self.device,'virtual-a','开灯')
        self.assertEqual(VirtualHome(MemoryStore(self.root/'memory.sqlite')).state(self.device)['power'],'ON')

    def test_room_isolation_and_read_scope(self):
        self.home.execute('child',self.device,'virtual-a','开灯')
        self.assertEqual(self.home.state(ROOMS[0]['device_id'])['power'],'OFF')
        limited={**self.identity,'device_ids':[self.device]}
        self.assertEqual(len(self.home.view(limited)['rooms']),1)

    def test_child_command_is_idempotent(self):
        first=self.home.execute('child',self.device,'virtual-a','开灯')
        self.assertEqual(first,self.home.execute('child',self.device,'virtual-a','开灯'))
        self.assertEqual(self.home.state(self.device)['seq'],1)
        with self.assertRaises(AppError):self.home.execute('child',self.device,'virtual-b','关灯')

    def test_no_change_before_authorization_and_replay_is_safe(self):
        task=self.submit()
        self.assertEqual(task['status'],'PENDING_AUTHORIZATION')
        self.assertEqual(self.home.state(self.device)['power'],'OFF')
        result=self.authorize(task)
        self.assertEqual(result['outcome'],'VerifiedVirtualState')
        seq=self.home.state(self.device)['seq']
        self.assertEqual(self.authorize(task),result)
        self.assertEqual(self.home.state(self.device)['seq'],seq)

    def test_denied_and_conflicting_authorization(self):
        task=self.submit()
        self.assertEqual(self.authorize(task,False)['status'],'DENIED')
        with self.assertRaises(AppError):self.authorize(task,True)
        self.assertEqual(self.home.state(self.device)['power'],'OFF')

    def test_room_text_resolves_the_correct_device(self):
        task=self.submit('客厅开灯')
        self.assertEqual(task['device_id'],ROOMS[0]['device_id'])
        self.authorize(task)
        self.assertEqual(self.home.state(self.device)['power'],'OFF')

    def test_unknown_and_hypothetical_phrases_are_not_direct_actions(self):
        for text in ['不要开灯','如果我开灯呢','你觉得应该开灯吗','刚才开灯','书房和客厅开灯','以后开灯','亮度再高一点']:
            with self.subTest(text=text):self.assertIsNone(self.submit(text))

    def test_request_id_conflict_and_account_isolation(self):
        task=self.submit()
        with self.assertRaises(AppError):self.submit('关灯')
        with self.assertRaises(AppError):self.store.task(self.peer['id'],task['request_id'])
        with self.assertRaises(AppError):self.flow.authorize(self.peer,{'request_id':task['request_id'],'approved':True})

    def test_unavailable_device_never_becomes_success(self):
        value=self.home.state(self.device)
        with self.store.db() as db:
            value['online']=False
            db.execute('UPDATE virtual_devices SET data=? WHERE id=?',(json.dumps(value),self.device))
        self.assertEqual(self.submit()['outcome'],'VIRTUAL_OFFLINE')

    def test_brightness_gap_does_not_change_state(self):
        self.assertEqual(self.submit('灯亮度调到60%')['kind'],'capability_gap')
        self.assertEqual(self.home.state(self.device)['brightness'],50)

    def test_missing_credentials_produces_an_honest_blocked_job(self):
        with patch('tools.personalization.development.codearts_environment',side_effect=AppError('未授权',409,'CODEARTS_AUTH_REQUIRED')):
            job=self.manager.start(self.identity,{'request_id':'dev','capability':'brightness','approved':True})
        self.assertEqual(job['status'],'BLOCKED')
        self.assertIsNone(self.manager.active())
        with self.assertRaises(AppError):self.manager.activate(self.identity,'dev',{'approved':True})

    def test_accepted_fixture_is_activated_then_separately_authorized(self):
        self.install_fixture()
        task=self.submit('灯亮度调到60%')
        self.assertEqual(task['status'],'PENDING_AUTHORIZATION')
        self.assertEqual(self.home.state(self.device)['brightness'],50)
        result=self.authorize(task)
        self.assertEqual(result['status'],'SUCCESS')
        state=self.home.state(self.device)
        self.assertEqual(state['brightness'],60)
        self.assertEqual(state['power'],'OFF')

    def test_changed_candidate_stops_action_and_cross_user_activation(self):
        self.install_fixture()
        task=self.submit('灯亮度调到60%')
        (self.root/'.local/virtual-development/fixture-job/source/capability.py').write_bytes((SOURCE+'# changed').encode('utf-8'))
        self.assertEqual(self.authorize(task)['status'],'UNKNOWN')
        self.assertEqual(self.home.state(self.device)['brightness'],50)
        with self.assertRaises(AppError):self.manager.get(self.peer['id'],'fixture-job')

    def test_original_scene_learning_runs_through_virtual_authorization(self):
        body={'request_id':'teach','session_id':'core','device_id':self.device,'text':'记住，阅读时保持开灯，结束后恢复自动，回答简短。'}
        taught=self.app.submit(self.identity,body)
        self.app.authorize(self.identity,{'request_id':taught['request_id'],'approved':True})
        task=self.app.submit(self.identity,{**body,'request_id':'apply','text':'我要看会儿书，帮我准备一下。'})
        self.assertEqual(task['status'],'PENDING_AUTHORIZATION')
        task=self.app.authorize(self.identity,{'request_id':task['request_id'],'approved':True})
        self.assertEqual(task['outcome'],'VerifiedVirtualState')
        self.assertEqual(self.home.state(self.device)['power'],'ON')
        self.assertEqual(self.store.learning(self.identity['id'])['episodes'][0]['execution_mode'],'virtual_home')

    def test_two_person_agreement_blocks_direct_control(self):
        self.app.identity_catalog={u['id']:u for u in (self.identity,self.peer)}
        relation=self.app.propose_relationship(self.identity,{'peer_id':self.peer['id'],'kind':'roommate','space_name':'书房','device_id':self.device,'ttl_seconds':86400})
        relation=self.store.consent_relationship(self.peer['id'],relation['id'],{'expected_version':relation['version']})
        agreement=self.store.propose_agreement(self.identity['id'],relation['id'],{'blocked_target':'ON','conditions':{'other_resting':True}})
        self.store.consent_agreement(self.peer['id'],agreement['id'],{'expected_version':agreement['version']})
        self.assertEqual(self.submit(conditions={'other_resting':True})['outcome'],'SharedConstraint')
        self.assertEqual(self.submit(request_id='clear',conditions={'other_resting':False})['status'],'PENDING_AUTHORIZATION')

    def test_candidate_expression_has_no_arbitrary_execution(self):
        for source in ['import os\n'+SOURCE,SOURCE+'\nprint(1)',SOURCE.replace('value}', '__import__("os")}'),SOURCE.replace('state["power"]','"ON"'),SOURCE.replace('def apply','@staticmethod\ndef apply')]:
            with self.subTest(source=source):
                with self.assertRaises(AppError):validate_source(source)
        self.assertEqual(accept_candidate(SOURCE)['test_count'],12)
        for value in [-1,101,True,1.5,'60']:
            with self.subTest(value=value):
                with self.assertRaises(AppError):apply_source(SOURCE,{'power':'OFF','control_mode':'AUTO'},value)

    def test_out_of_scope_device_and_extra_fields_are_rejected(self):
        with self.assertRaises(AppError):self.submit(device_id='physical-unknown')
        with self.assertRaises(AppError):self.submit(approved=True)


if __name__=='__main__':unittest.main()
