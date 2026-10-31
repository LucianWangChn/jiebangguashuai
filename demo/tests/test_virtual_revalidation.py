"""Synthetic revalidation evidence tests; never invokes CodeArts or loads credentials."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from tools.personalization.development import DevelopmentManager
from tools.personalization.domain import AppError
from tools.personalization.store import MemoryStore
from tools.personalization.virtual_home import VirtualHome, ROOMS

SOURCE='def apply(state,value): return {"power":state["power"],"control_mode":state["control_mode"],"brightness":value}\n'


class RevalidationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        store=MemoryStore(self.root/'memory.sqlite');self.manager=DevelopmentManager(store,self.root,VirtualHome(store))
        self.identity={'id':'fixture-owner','device_ids':[r['device_id'] for r in ROOMS]}
        self.job={'id':'fixture-job','status':'FAILED','detail':'隔离候选仓库存在未允许的文件变更。','events':[]}
        self.manager._save(self.identity['id'],self.job)
        self.directory=self.root/'.local/virtual-development/fixture-job';self.source=self.directory/'source'
        self.source.mkdir(parents=True);subprocess.run(['git','init','--quiet'],cwd=self.source,check=True)
        (self.source/'capability.py').write_bytes(SOURCE.encode('utf-8'))
        prompt='TEST FIXTURE CAPABILITY_READY:'+'a'*32
        (self.directory/'request.txt').write_text(prompt,encoding='utf-8')
        events=[{'type':'tool_use','part':{'tool':'write','callID':'fixture-write','state':{'status':'completed','input':{'filePath':'capability.py','content':SOURCE}}}},
                {'type':'text','part':{'text':'CAPABILITY_READY:'+'a'*32}},
                {'type':'step_finish','part':{'reason':'stop'}}]
        for event in events:event['sessionID']='fixture-session'
        (self.directory/'events.jsonl').write_text('\n'.join(json.dumps(e) for e in events),encoding='utf-8')
        export={'info':{'id':'fixture-session','directory':str(self.source)},'messages':[{'info':{'role':'user'},'parts':[{'type':'text','text':prompt}]}]}
        (self.directory/'session.json').write_text(json.dumps(export),encoding='utf-8')

    def tearDown(self):self.temp.cleanup()

    def test_revalidation_is_owner_confirmed_and_does_not_call_model(self):
        with self.assertRaises(AppError):self.manager.revalidate(self.identity,'fixture-job',{'approved':False})
        with self.assertRaises(AppError):self.manager.revalidate({'id':'other'},'fixture-job',{'approved':True})
        with patch('tools.personalization.development.codearts_environment',side_effect=AssertionError('no credentials')),patch('tools.personalization.development.subprocess.Popen',side_effect=AssertionError('no CLI')):
            # Git inventory is independently tested; avoid Popen even for local Git in this test.
            with patch('tools.personalization.development.candidate_inventory',return_value={'business_paths':['capability.py'],'cli_bootstrap_metadata':{}}):
                result=self.manager.revalidate(self.identity,'fixture-job',{'approved':True})
        self.assertEqual(result['status'],'READY_FOR_ACTIVATION');self.assertEqual(result['tests']['test_count'],12)
        self.assertEqual(json.loads((self.directory/'initial-verdict.json').read_text(encoding='utf-8')),self.job)
        self.assertIsNone(self.manager.active())
        receipt=json.loads((self.directory/'receipt.json').read_text(encoding='utf-8'))
        self.assertEqual(receipt['revalidation'],'INDEPENDENT_NO_MODEL_RERUN')
        self.assertIn('ORIGINAL_WORKER',receipt['exit_code_evidence'])

    def test_supervisor_modified_source_fails_and_preserves_first_failure(self):
        (self.source/'capability.py').write_bytes((SOURCE+'# changed\n').encode('utf-8'))
        with self.assertRaises(AppError):self.manager.revalidate(self.identity,'fixture-job',{'approved':True})
        original=(self.directory/'initial-verdict.json').read_bytes()
        self.assertEqual(self.manager.get(self.identity['id'],'fixture-job')['status'],'FAILED')
        (self.source/'capability.py').write_bytes(SOURCE.encode('utf-8'))
        result=self.manager.revalidate(self.identity,'fixture-job',{'approved':True})
        self.assertEqual(result['status'],'READY_FOR_ACTIVATION')
        self.assertEqual((self.directory/'initial-verdict.json').read_bytes(),original)

    def test_wrong_session_export_or_immutable_verdict_blocks_revalidation(self):
        export=json.loads((self.directory/'session.json').read_text(encoding='utf-8'));export['info']['id']='other'
        (self.directory/'session.json').write_text(json.dumps(export),encoding='utf-8')
        with self.assertRaises(AppError):self.manager.revalidate(self.identity,'fixture-job',{'approved':True})
        (self.directory/'initial-verdict.json').write_text('{}',encoding='utf-8')
        with self.assertRaises(AppError):self.manager.revalidate(self.identity,'fixture-job',{'approved':True})
        self.assertFalse((self.directory/'receipt.json').exists());self.assertIsNone(self.manager.active())

    def test_running_and_unrelated_failure_cannot_be_revalidated(self):
        self.manager.running=True
        with self.assertRaises(AppError):self.manager.revalidate(self.identity,'fixture-job',{'approved':True})
        self.manager.running=False;self.job['detail']='different failure';self.manager._save(self.identity['id'],self.job)
        with self.assertRaises(AppError):self.manager.revalidate(self.identity,'fixture-job',{'approved':True})
        self.assertFalse((self.directory/'initial-verdict.json').exists())
