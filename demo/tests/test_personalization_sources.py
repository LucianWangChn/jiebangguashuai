"""Intent/source regressions. No network models, credentials or cloud changes."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import jsonschema

from tools.personalization.app import PersonalizationApp
from tools.personalization.development import DevelopmentManager, codearts_environment
from tools.personalization.domain import AppError
from tools.personalization.examples import load_examples
from tools.personalization.household import DEVICES, DeviceWorkflow
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore
from tools.personalization.virtual_home import HomeWorkflow, VirtualHome


class SourceIntentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = MemoryStore(self.root / 'memory.sqlite')
        self.home = VirtualHome(self.store)
        self.app = PersonalizationApp(self.store, LocalPlanner(), self.home)
        self.user = {'id': 'source-user', 'label': 'TEST', 'device_ids': [d['device_id'] for d in DEVICES]}
        self.manager = DevelopmentManager(self.store, self.root, self.home)
        self.flow = HomeWorkflow(self.app, self.home, self.manager)
        self.devices = DeviceWorkflow(self.app, self.home, self.manager)
        self.index = 0

    def tearDown(self):
        self.temp.cleanup()

    def body(self, text):
        self.index += 1
        return {'request_id': 'source-' + str(self.index), 'session_id': 'source-session', 'device_id': 'virtual-study-light', 'text': text}

    def teach(self, name='阅读'):
        task = self.app.submit(self.user, self.body(f'记住，{name}时保持开灯，结束后恢复自动。'))
        self.assertEqual(task['status'], 'PENDING_CONFIRMATION')
        return self.app.authorize(self.user, {'request_id': task['request_id'], 'approved': True})

    def validate(self, value, definition, file='personalization'):
        schema = json.loads(Path(f'book/contracts/{file}.schema.json').read_text(encoding='utf-8'))
        jsonschema.Draft202012Validator({**schema, '$ref': '#/$defs/' + definition}).validate(value)

    def test_casual_and_unrelated_today_do_not_create_memory_or_actions(self):
        self.teach()
        for text in ('今天工作不太顺', '我有点累', '今天吃面条', '以后再聊'):
            with self.subTest(text=text):
                task = self.app.submit(self.user, self.body(text))
                self.assertNotIn(task['kind'], ('memory', 'action'))
                self.assertFalse(task['plan'])
                self.assertIsNone(task['candidate'])
        self.assertEqual(len(self.store.list(self.user['id'])), 1)

    def test_unknown_does_not_suggest_teaching_a_reading_habit(self):
        task = self.app.submit(self.user, self.body('桌上的东西挺好看'))
        self.assertNotIn('请先教我', task['detail'])
        self.assertNotIn('阅读', task['detail'])
        self.assertFalse(task['memory'])

    def test_scene_named_rest_does_not_become_a_claim_about_other_residents(self):
        self.teach('休息')
        for text in ('进入休息状态。', '我要休息，帮我准备一下。', '今天休息先关灯，别改我的习惯。'):
            task = self.app.submit(self.user, self.body(text))
            self.assertEqual(task['status'], 'PENDING_AUTHORIZATION', task['detail'])
            self.assertEqual(task['kind'], 'action')
            self.assertNotIn('other_resting', task['conditions'])

    def test_actual_rest_claim_still_requires_condition_confirmation(self):
        self.teach('休息')
        task = self.app.submit(self.user, self.body('室友在休息，帮我准备休息场景'))
        self.assertEqual(task['kind'], 'dialogue')
        self.assertEqual(task['status'], 'PENDING_CONFIRMATION')
        self.assertFalse(task['plan'])

    def test_colloquial_direct_light_commands_keep_separate_authorization(self):
        for text, target in [('小星，帮我把书房的灯开一下吧', 'ON'), ('这次书房灯关上吧', 'OFF'), ('请开一下书房灯', 'ON')]:
            before = self.home.state('virtual-study-light')['seq']
            task = self.flow.submit(self.user, self.body(text))
            self.assertIsNotNone(task, text)
            self.assertEqual(task['status'], 'PENDING_AUTHORIZATION')
            self.assertEqual(task['value'], target)
            self.assertEqual(self.home.state('virtual-study-light')['seq'], before)
            self.assertEqual(task['provenance']['text'], text)

    def test_colloquial_appliance_commands_and_negative_boundaries(self):
        for text in ('帮我把客厅电视开一下吧', '小星，客厅音响关上吧', '请启动一下扫地机'):
            task = self.devices.natural(self.user, self.body(text))
            self.assertIsNotNone(task, text)
            self.assertEqual(task['status'], 'PENDING_AUTHORIZATION')
            self.assertEqual(task['provenance']['text'], text)
        for text in ('以后帮我打开电视', '不要打开客厅电视', '如果打开电视会怎样', '他说“打开电视”', '能不能打开电视', '我买了一个打开就响的音响'):
            self.assertIsNone(self.devices.natural(self.user, self.body(text)), text)

    def test_provenance_keeps_original_input_and_timestamp_across_authorization(self):
        self.teach()
        body = self.body('我要阅读，帮我准备一下。')
        task = self.app.submit(self.user, body)
        original = dict(task['provenance'])
        done = self.app.authorize(self.user, {'request_id': task['request_id'], 'approved': True})
        self.assertEqual(done['provenance'], original)
        episode = self.store.learning(self.user['id'])['episodes'][0]
        self.assertEqual(episode['provenance']['text'], body['text'])
        self.assertEqual(episode['provenance']['kind'], 'USER_MESSAGE')
        self.validate(episode, 'episode')
        graph = self.app.graph(self.user)
        self.validate(graph, 'memory_graph')
        self.assertEqual(next(n for n in graph['nodes'] if n['type'] == 'episode')['provenance'], original)
        self.assertFalse(self.store.learning('other-user')['episodes'])

    def test_old_records_are_not_backfilled_with_fictional_quotes_or_dates(self):
        self.teach()
        task = self.app.submit(self.user, self.body('进入阅读状态'))
        with self.store.db() as db:
            row = json.loads(db.execute('SELECT data FROM episodes WHERE task_id=?', (task['request_id'],)).fetchone()[0])
            row.pop('provenance')
            db.execute('UPDATE episodes SET data=? WHERE task_id=?', (json.dumps(row), task['request_id']))
        node = next(n for n in self.app.graph(self.user)['nodes'] if n['type'] == 'episode')
        self.assertNotIn('provenance', node)
        self.assertIn('时间未留存', node['label'])
        self.assertNotIn('模拟对话', node['detail'])

    def test_simulation_metadata_is_internal_and_cannot_be_submitted_by_clients(self):
        self.teach('观影')
        body = self.body('进入观影状态')
        for extra in ('provenance', '_simulation', 'simulation'):
            with self.assertRaises(AppError):
                self.app.submit(self.user, {**body, extra: {'kind': 'SIMULATED_DIALOGUE'}})
        task = self.app.submit(self.user, body, _simulation={'run_id': 'test-fiction', 'simulated_at': 1790856000})
        self.assertEqual(task['provenance']['kind'], 'SIMULATED_DIALOGUE')
        self.assertGreater(task['provenance']['captured_at'], task['provenance']['simulated_at'])
        self.validate(task['provenance'], 'provenance')

    def test_readiness_distinguishes_configuration_from_live_authentication_and_hides_values(self):
        with patch('tools.personalization.development.codearts_environment', return_value=('test-cli', {'CODEARTS_CLI_SK': 'secret-do-not-return'})), patch('tools.personalization.development.subprocess.run', return_value=subprocess.CompletedProcess([], 0, b'26.8.8\n', b'')) as run:
            status = self.manager.readiness()
            self.assertTrue(status['can_start'])
            self.assertEqual(status['authentication'], 'NOT_TESTED')
            self.validate(status, 'development_readiness', 'virtual-home')
            self.manager.readiness()
            self.assertEqual(run.call_count, 1)
            self.assertNotIn('secret-do-not-return', json.dumps(status))

    def test_missing_runtime_and_auth_are_separate_preflight_failures(self):
        for code, state, credentials in [('CODEARTS_AUTH_REQUIRED', 'AUTH_REQUIRED', 'MISSING'), ('CODEARTS_NOT_FOUND', 'RUNTIME_MISSING', 'CONFIGURED')]:
            self.manager.readiness_cache = None
            with patch('tools.personalization.development.codearts_environment', side_effect=AppError('secret raw vendor error', 409, code)), patch('tools.personalization.development.shutil.which', return_value=None):
                status = self.manager.readiness()
                self.assertFalse(status['can_start'])
                self.assertEqual(status['state'], state)
                self.assertEqual(status['checks']['credentials'], credentials)
                self.assertNotIn('secret raw vendor error', json.dumps(status))

    def test_linux_child_environment_is_dedicated_and_preflight_does_not_create_cache(self):
        cli = self.root / 'official-native-codearts'
        cli.write_bytes(b'TEST FIXTURE NOT EXECUTED')
        with patch('tools.personalization.development.WINDOWS', False), patch.dict('os.environ', {
                'CODEARTS_CLI_PATH': str(cli), 'CODEARTS_CLI_AK': 'fixture-ak-only', 'CODEARTS_CLI_SK': 'fixture-sk-only',
                'JBG_MAAS_API_KEY': 'must-not-forward', 'NODE_TLS_REJECT_UNAUTHORIZED': '0'}, clear=True):
            _, environment = codearts_environment(self.root, initialize=False)
        self.assertEqual(environment['SCENARIO'], 'codeartsdoer')
        self.assertTrue(environment['HOME'].startswith(str(self.root)))
        self.assertNotIn('JBG_MAAS_API_KEY', environment)
        self.assertNotIn('NODE_TLS_REJECT_UNAUTHORIZED', environment)
        self.assertFalse((self.root / '.local/codearts-product-runtime').exists())

    def test_example_loader_does_not_accept_unlabelled_resident_records(self):
        self.teach()
        self.app.submit(self.user, self.body('进入阅读状态'))
        graph = self.app.graph(self.user)
        path = self.root / 'graph.json'
        path.write_text(json.dumps(graph), encoding='utf-8')
        with self.assertRaises(AppError):
            load_examples(path)
        graph['dataset']['source'] = 'SIMULATED'
        path.write_text(json.dumps(graph), encoding='utf-8')
        with self.assertRaises(AppError):
            load_examples(path)


if __name__ == '__main__':
    unittest.main()
