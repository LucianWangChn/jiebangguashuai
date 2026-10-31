"""Local fixtures only: never call CodeArts, access credentials or mutate cloud."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.personalization.development import DevelopmentManager, verify_export_binding, CLI_LOCALE_SUFFIX
from tools.personalization.development_verify import verify
from tools.personalization.domain import AppError
from tools.personalization.store import MemoryStore
from tools.personalization.workbench import public_text
from demo.tests.test_virtual_energy import REFERENCE, IGNORES_QUIET
from demo.tests import test_virtual_home_http as http_fixture


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.manager = DevelopmentManager(MemoryStore(self.root / 'db.sqlite'), self.root, None)
        self.job = {'id': 'workbench-fixture', 'capability': 'energy_scheduler', 'status': 'RUNNING',
                    'events': [], 'created_at': 1, 'detail': 'fixture, not CodeArts live proof'}
        self.directory = self.root / '.local/virtual-development' / self.job['id']
        (self.directory / 'source').mkdir(parents=True)
        self.manager._save('alice', self.job, 'dispatch', '宿主已启动')

    def tearDown(self):
        self.temp.cleanup()

    def write_events(self, events, suffix=''):
        (self.directory / 'events.jsonl').write_text('\n'.join(json.dumps(e) for e in events) + suffix, encoding='utf-8')

    def test_live_public_text_tools_and_partial_json_tail(self):
        self.write_events([{'type': 'reasoning', 'part': {'text': 'PRIVATE_CHAIN'}},
                           {'type': 'text', 'part': {'text': '公开答复'}},
                           {'type': 'tool_use', 'part': {'tool': 'write', 'state': {'status': 'completed',
                            'input': {'filePath': str(self.directory / 'source/policy.py')}, 'output': 'done'}}}], '\n{"incomplete')
        (self.directory / 'request.txt').write_text('实际任务 CAPABILITY_READY:0123456789abcdef', encoding='utf-8')
        value = self.manager.workbench('alice', self.job['id'])
        text = json.dumps(value, ensure_ascii=False)
        self.assertIn('公开答复', text)
        self.assertIn('write policy.py', text)
        self.assertIn('宿主已启动', text)
        self.assertNotIn('PRIVATE_CHAIN', text)
        self.assertNotIn('0123456789abcdef', text)
        self.assertNotIn(str(self.root), text)
        self.assertEqual(value['records'][1]['kind'], 'user')

    def test_owner_cannot_read_other_workspace(self):
        with self.assertRaises(AppError) as error:
            self.manager.workbench('bob', self.job['id'])
        self.assertEqual(error.exception.status, 404)

    def test_projection_is_bounded_and_does_not_read_runtime_secrets(self):
        (self.directory / 'runtime').mkdir()
        (self.directory / 'runtime/secret.txt').write_text('NEVER_EXPOSE')
        self.write_events([{'type': 'text', 'part': {'text': str(i)}} for i in range(230)])
        value = self.manager.workbench('alice', self.job['id'])
        self.assertTrue(value['truncated'])
        self.assertLessEqual(len(value['records']), 200)
        self.assertNotIn('NEVER_EXPOSE', json.dumps(value))

    def test_redacts_credentials_paths_ansi_and_opaque_values(self):
        text = public_text('\x1b[31mCODEARTS_CLI_AK=private-value Bearer access-token /root/config C:\\Users\\alice\\file https://example.com/key {"CODEARTS_CLI_SK": "json-secret"} ' + 'AbCdeFgh0123456789'*3)
        for forbidden in ('private-value', 'access-token', '/root/config', 'alice', 'example.com', 'AbCdeFgh', 'json-secret'):
            self.assertNotIn(forbidden, text)

    def test_candidate_can_be_seen_before_acceptance_and_drift_is_explicit(self):
        source = self.directory / 'source/policy.py'
        source.write_text(REFERENCE, encoding='utf-8')
        value = self.manager.workbench('alice', self.job['id'])
        self.assertFalse(value['files'][0]['accepted'])
        verify(source, 'energy_scheduler', self.directory / 'verification.json')
        self.assertTrue(self.manager.workbench('alice', self.job['id'])['verification']['current_bytes_match'])
        source.write_text(REFERENCE + '\n', encoding='utf-8')
        self.assertFalse(self.manager.workbench('alice', self.job['id'])['verification']['current_bytes_match'])

    def test_actual_compile_report_and_multidevice_output(self):
        source = self.directory / 'source/policy.py'
        source.write_text(REFERENCE, encoding='utf-8')
        report = verify(source, 'energy_scheduler', self.directory / 'verification.json')
        self.assertTrue(report['passed'])
        self.assertEqual(report['acceptance']['test_count'], 40)
        self.assertEqual(len(report['cases']), 41)
        self.assertEqual(report['source_sha256'], hashlib.sha256(source.read_bytes()).hexdigest())
        self.assertTrue((self.directory / 'verification.pyc').is_file())
        example = report['cases'][-1]
        self.assertEqual(len(example['input']['devices']), 3)
        self.assertEqual(len(example['output']['scheduled']) + len(example['output']['deferred']), 3)

    def test_failed_candidate_keeps_report_and_is_not_accepted(self):
        source = self.directory / 'source/policy.py'
        source.write_text(IGNORES_QUIET, encoding='utf-8')
        report = verify(source, 'energy_scheduler', self.directory / 'verification.json')
        self.assertFalse(report['passed'])
        self.assertFalse(report['steps'][-1]['passed'])
        self.assertNotIn('acceptance', report)
        self.assertFalse(self.manager.workbench('alice', self.job['id'])['verification']['passed'])

    def test_invalid_syntax_and_io_are_never_executed(self):
        source = self.directory / 'source/policy.py'
        for content in ('not python !', "open('side-effect','w').write('bad')"):
            source.write_text(content)
            self.assertFalse(verify(source, 'energy_scheduler', self.directory / 'verification.json')['passed'])
        self.assertFalse((self.root / 'side-effect').exists())

    def test_worker_is_an_actual_subprocess_with_exit_code(self):
        source = self.directory / 'source/policy.py'
        source.write_text(REFERENCE)
        result = subprocess.run([sys.executable, '-B', '-m', 'tools.personalization.development_verify', '--source', str(source),
                                 '--capability', 'energy_scheduler', '--report', str(self.directory / 'verification.json')],
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)['passed'])

    def test_start_context_binding_and_cross_owner_id_collision(self):
        body = {'request_id': 'job-collision', 'capability': 'energy_scheduler', 'approved': True, 'brief': '家庭节能'}
        identity = {'id': 'alice', 'device_ids': ['fixture-device']}
        with patch('tools.personalization.development.codearts_environment', side_effect=AppError('fixture no auth')):
            original = self.manager.start(identity, body)
            self.assertEqual(self.manager.start(identity, body), original)
            with self.assertRaises(AppError):
                self.manager.start(identity, {**body, 'brief': 'changed'})
            with self.assertRaises(AppError):
                self.manager.start({**identity, 'id': 'bob'}, body)
        self.assertEqual(self.manager.get('alice', body['request_id']), original)

    def test_brief_and_extra_input_rejected(self):
        for patch_body in ({'brief': 'x'*1001}, {'brief': '\x00'}, {'command': 'arbitrary shell'}):
            with self.assertRaises(AppError):
                self.manager.start({'id': 'alice', 'device_ids': ['fixture']}, {'request_id': 'invalid', 'capability': 'energy_scheduler', 'approved': True, **patch_body})

    def test_exact_cli_quoted_transport_binds_without_generic_unescaping(self):
        prompt = 'Input {"devices": []}\nCAPABILITY_READY:unique-nonce'
        text = '"' + prompt.replace('"', '\\"') + '"' + CLI_LOCALE_SUFFIX
        export = {'info': {'id': 'bound-session', 'directory': str(self.directory / 'source')},
                  'messages': [{'info': {'role': 'user'}, 'parts': [{'type': 'text', 'text': text}]}]}
        self.assertEqual(verify_export_binding(export, prompt, self.directory / 'source', 'bound-session'), 'EXACT_QUOTED_LOCALE_ENVELOPE')
        for changed in (text.replace('unique-nonce', 'stale-nonce'), text.replace('devices', 'changed'), text+'extra', text.replace('重要提示', 'different')):
            export['messages'][0]['parts'][0]['text'] = changed
            with self.assertRaises(AppError):
                verify_export_binding(export, prompt, self.directory / 'source', 'bound-session')
        export['messages'][0]['parts'][0]['text'] = text
        with self.assertRaises(AppError):
            verify_export_binding(export, prompt, self.directory / 'source', 'other-session')
        with self.assertRaises(AppError):
            verify_export_binding(export, prompt, self.root / 'other', 'bound-session')

    def test_product_run_wires_actual_host_worker_without_credentials(self):
        """Mock only vendor process/export/inventory, run the real verifier child."""
        if getattr(self, 'plan_enabled', False):
            secret = self.root / '.local/codearts-product-runtime/config/maas-plan.json'
            secret.parent.mkdir(parents=True, exist_ok=True)
            secret.write_text(json.dumps({'api_key':'test-only-key-'+'x'*40,'base_url':'https://api.modelarts-maas.com/plan/v2','model':'deepseek-v4.1-flash'}))
            secret.chmod(0o600)
        job = {**self.job, 'id': 'new-run-fixture', 'brief': '协调家庭电器', 'events': []}
        real_run = subprocess.run
        real_popen = subprocess.Popen
        capture = {}
        self_test = self
        class VendorProcess:
            pid = 123
            def __init__(self, args, **kwargs):
                prompt = args[-1]
                capture['model'] = args[args.index('--model')+1]
                if getattr(self_test, 'plan_enabled', False):
                    config = json.loads(Path(kwargs['env']['OPENCODE_CONFIG']).read_text())
                    self_test.assertEqual(config['provider']['maas-plan']['options']['baseURL'], 'https://api.modelarts-maas.com/plan/v2')
                    self_test.assertFalse(any('MAAS' in k for k in kwargs['env']))
                capture['prompt'] = prompt
                capture['directory'] = kwargs['cwd']
                nonce = prompt.rsplit('CAPABILITY_READY:', 1)[1]
                (kwargs['cwd'] / 'policy.py').write_bytes(REFERENCE.encode())
                events = [{'type': 'tool_use', 'sessionID': 'fixture-session', 'part': {'callID': 'write1', 'tool': 'write',
                           'state': {'status': 'completed', 'input': {'filePath': 'policy.py', 'content': REFERENCE}}}},
                          {'type': 'text', 'sessionID': 'fixture-session', 'part': {'text': 'CAPABILITY_READY:' + nonce}},
                          {'type': 'step_finish', 'sessionID': 'fixture-session', 'part': {'reason': 'stop'}}]
                kwargs['stdout'].write('\n'.join(json.dumps(e) for e in events).encode())
            def wait(self, timeout):
                return 0
        def controlled_run(args, **kwargs):
            if args[0] == sys.executable:
                self.assertFalse(any(k.startswith(('CODEARTS_', 'JBG_')) for k in kwargs['env']))
                # Test root is a temp product workspace; module lives in repository.
                kwargs['cwd'] = Path(__file__).resolve().parents[2]
                return real_run(args, **kwargs)
            if args[0] == 'git':
                return subprocess.CompletedProcess(args, 0, b'', b'')
            if args[1] == '--version':
                return subprocess.CompletedProcess(args, 0, b'26.8.8', b'')
            export = {'info': {'id': 'fixture-session', 'directory': str(capture['directory'])},
                      'messages': [{'info': {'role': 'user'}, 'parts': [{'type': 'text', 'text': capture['prompt']}]}]}
            return subprocess.CompletedProcess(args, 0, json.dumps(export).encode(), b'')
        environment = {'CODEARTS_CLI_AK': 'TEST_ONLY_NOT_A_CREDENTIAL', 'CODEARTS_CLI_SK': 'TEST_ONLY_NOT_A_CREDENTIAL'}
        with patch('tools.personalization.development.subprocess.run', side_effect=controlled_run), \
             patch('tools.personalization.development.subprocess.Popen', side_effect=VendorProcess), \
             patch('tools.personalization.development.candidate_inventory', return_value={'business_paths': ['policy.py']}):
            # Popen patch also affects subprocess.run, so let real child use original Popen.
            def host_run(args, **kwargs):
                if args[0] == sys.executable:
                    with patch('subprocess.Popen', real_popen):
                        return controlled_run(args, **kwargs)
                return controlled_run(args, **kwargs)
            with patch('tools.personalization.development.subprocess.run', side_effect=host_run):
                self.manager._run('alice', job, 'fixture-vendor', environment)
        result = self.manager.get('alice', job['id'])
        self.assertEqual(result['status'], 'READY_FOR_ACTIVATION', result['detail'])
        self.assertEqual(result['process']['verification_exit_code'], 0)
        self.assertIn('协调家庭电器', capture['prompt'])
        self.assertTrue(self.manager.workbench('alice', job['id'])['verification']['passed'])
        self.assertEqual(environment, {})

    def test_plan_product_run_copies_private_config_and_verifies_without_key(self):
        self.plan_enabled = True
        self.test_product_run_wires_actual_host_worker_without_credentials()
        job = self.manager.get('alice', 'new-run-fixture')
        self.assertEqual(job['model'], 'maas-plan/deepseek-v4.1-flash')

    def test_quoted_export_failure_revalidates_same_bytes_without_vendor_rerun(self):
        job = {**self.job, 'status': 'FAILED', 'detail': '导出会话未绑定当前请求与隔离目录。'}
        self.manager._save('alice', job)
        nonce = 'a'*32
        prompt = 'Plan {"devices": []}\nCAPABILITY_READY:' + nonce
        (self.directory / 'request.txt').write_text(prompt)
        (self.directory / 'source/policy.py').write_bytes(REFERENCE.encode())
        subprocess.run(['git', 'init', '--quiet'], cwd=self.directory / 'source', check=True)
        self.write_events([{'type': 'tool_use', 'sessionID': 'quoted-session', 'part': {'callID': 'write1', 'tool': 'write', 'state': {
            'status': 'completed', 'input': {'filePath': 'policy.py', 'content': REFERENCE}}}},
            {'type': 'text', 'sessionID': 'quoted-session', 'part': {'text': 'CAPABILITY_READY:' + nonce}},
            {'type': 'step_finish', 'sessionID': 'quoted-session', 'part': {'reason': 'stop'}}])
        export = {'info': {'id': 'quoted-session', 'directory': str(self.directory / 'source')}, 'messages': [
            {'info': {'role': 'user'}, 'parts': [{'type': 'text', 'text': '"' + prompt.replace('"', '\\"') + '"' + CLI_LOCALE_SUFFIX}]}]}
        (self.directory / 'session.json').write_text(json.dumps(export))
        (self.directory / 'process-result.json').write_text(json.dumps({'cli_exit_code': 0}))
        real_run = subprocess.run
        def run(args, **kwargs):
            if args[0] == sys.executable:
                kwargs['cwd'] = Path(__file__).resolve().parents[2]
            else:
                self.assertEqual(args[0], 'git')  # No version, run, export or credentials.
            return real_run(args, **kwargs)
        with patch('tools.personalization.development.subprocess.run', side_effect=run), \
             patch('tools.personalization.development.codearts_environment', side_effect=AssertionError('No credentials or vendor call')):
            result = self.manager.revalidate({'id': 'alice'}, job['id'], {'approved': True})
        self.assertEqual(result['status'], 'READY_FOR_ACTIVATION')
        self.assertEqual(result['process']['verification_exit_code'], 0)
        self.assertEqual(json.loads((self.directory / 'initial-verdict.json').read_text())['detail'], job['detail'])
        self.assertEqual((self.directory / 'source/policy.py').read_bytes(), REFERENCE.encode())
        self.assertNotIn('activation', [e['stage'] for e in result['events']])


class WorkbenchHTTPTests(unittest.TestCase):
    setUp = http_fixture.VirtualHTTPTests.setUp
    tearDown = http_fixture.VirtualHTTPTests.tearDown
    call = http_fixture.VirtualHTTPTests.call
    def test_workbench_owner_and_auth_boundary(self):
        job = {'id': 'http-workbench', 'capability': 'energy_scheduler', 'status': 'FAILED', 'events': [], 'detail': 'fixture'}
        self.server.development._save(self.users[0]['id'], job)
        path = '/api/v1/development/jobs/http-workbench/workbench'
        self.assertEqual(self.call(path, token='wrong')[0], 401)
        self.assertEqual(self.call(path, token=self.users[1]['token'])[0], 404)
        status, raw = self.call(path)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)['status'], 'FAILED')
        self.assertEqual(self.call(path, 'POST', {})[0], 404)
