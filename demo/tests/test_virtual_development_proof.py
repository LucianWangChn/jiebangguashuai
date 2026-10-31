import json
import tempfile
import unittest
from pathlib import Path
from tools.personalization.development import verify_transcript
from tools.personalization.domain import AppError


class DevelopmentProofTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.events=[{'type':'tool_use','sessionID':'fixture-session','part':{'callID':'call1','tool':'write','state':{'status':'completed','input':{'filePath':'capability.py'},'metadata':{}}}},
                     {'type':'text','sessionID':'fixture-session','part':{'text':'CAPABILITY_READY:fixture-nonce'}},
                     {'type':'step_finish','sessionID':'fixture-session','part':{'reason':'stop'}}]
    def tearDown(self):self.temp.cleanup()
    def verify(self):return verify_transcript('\n'.join(json.dumps(e) for e in self.events),'fixture-nonce',self.root)
    def test_complete_fixture_proof_is_bound(self):self.assertEqual(self.verify(),'fixture-session')
    def test_prompt_echo_is_not_final_completion(self):
        self.events[1]['type']='tool_use'
        with self.assertRaises(AppError):self.verify()
    def test_stale_nonce_is_rejected(self):
        self.events[1]['part']['text']='CAPABILITY_READY:old-nonce'
        with self.assertRaises(AppError):self.verify()
    def test_unfinished_tool_is_rejected(self):
        self.events[0]['part']['state']['status']='running'
        with self.assertRaises(AppError):self.verify()
    def test_truncated_read_is_not_complete(self):
        self.events.insert(0,{'type':'tool_use','sessionID':'fixture-session','part':{'callID':'call-read','tool':'read','state':{'status':'completed','input':{'filePath':'capability.py'},'metadata':{'truncated':True}}}})
        with self.assertRaises(AppError):self.verify()
    def test_command_tool_is_not_allowed(self):
        self.events[0]['part']['tool']='bash'
        with self.assertRaises(AppError):self.verify()
    def test_path_escape_is_rejected(self):
        self.events[0]['part']['state']['input']['filePath']='../outside.py'
        with self.assertRaises(AppError):self.verify()
    def test_multiple_sessions_are_rejected(self):
        self.events[1]['sessionID']='other-session'
        with self.assertRaises(AppError):self.verify()
    def test_invalid_json_lines_are_not_silently_skipped(self):
        with self.assertRaises(AppError):verify_transcript('{broken','fixture-nonce',self.root)
    def test_latest_terminal_state_closes_same_call(self):
        event=json.loads(json.dumps(self.events[0]));event['part']['state']['status']='running';self.events.insert(0,event)
        self.assertEqual(self.verify(),'fixture-session')

    def test_readonly_listing_is_exactly_bounded(self):
        self.events.insert(0,{'type':'tool_use','sessionID':'fixture-session','part':{'callID':'listing','tool':'bash','state':{'status':'completed','input':{'command':'ls'},'metadata':{}}}})
        self.assertEqual(self.verify(),'fixture-session')
        self.events[0]['part']['state']['input']['command']='ls; echo unexpected'
        with self.assertRaises(AppError):self.verify()

    def test_source_directory_read_is_allowed(self):
        self.events.insert(0,{'type':'tool_use','sessionID':'fixture-session','part':{'callID':'directory-read','tool':'read','state':{'status':'completed','input':{'filePath':str(self.root)},'metadata':{}}}})
        self.assertEqual(self.verify(),'fixture-session')
