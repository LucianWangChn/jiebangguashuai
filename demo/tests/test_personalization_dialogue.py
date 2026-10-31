from __future__ import annotations

import copy
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from demo.tests.test_personalization import FakeProductAgent
from tools.personalization.app import PersonalizationApp
from tools.personalization.dialogue import AgentArtsUnderstanding, LocalUnderstanding, proposal, validate_proposal
from tools.personalization.domain import AppError
from tools.personalization.maas import MaaSUnderstanding
from tools.personalization.planner import AgentArtsPlanner, LocalPlanner
from tools.personalization.store import MemoryStore
import demo.tests.test_personalization_learning as learning_tests


class DialogueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'memory.sqlite'
        self.store = MemoryStore(self.path)
        self.upstream = FakeProductAgent()
        self.app = PersonalizationApp(self.store, LocalPlanner(), self.upstream)
        self.a = {'id': 'user-a', 'device_ids': ['test-light']}
        self.b = {'id': 'user-b', 'device_ids': ['test-light']}
        self.index = 0
        self.scene = self.teach()

    def tearDown(self):
        self.temp.cleanup()

    def ask(self, text, session='dialogue', user=None, **extra):
        self.index += 1
        return self.app.submit(user or self.a, {'request_id': 'd' + str(self.index), 'session_id': session, 'text': text, **extra})

    def confirm(self, task, approved=True, user=None):
        return self.app.authorize(user or self.a, {'request_id': task['request_id'], 'approved': approved})

    def teach(self, user=None):
        return self.confirm(self.ask('记住，阅读时保持开灯，结束后恢复自动。', user=user), user=user)['memory']

    def feedback_rule(self):
        source = self.ask('进入阅读状态。')
        fb = self.ask('不行，因为室友在休息。')
        self.assertEqual(fb['kind'], 'dialogue')
        self.confirm(fb)
        rule = self.ask('以后这种情况先问我。')
        self.assertEqual(rule['status'], 'PENDING_CONFIRMATION')
        self.confirm(rule)
        return source

    def test_current_statement_is_only_a_review_proposal(self):
        task = self.ask('室友在睡觉。')
        self.assertEqual((task['kind'], task['status']), ('dialogue', 'PENDING_CONFIRMATION'))
        self.assertEqual(task['dialogue']['facts'], {'other_resting': True})
        self.assertIsNone(self.store.confirmed_conditions(self.a['id'], 'dialogue', self.scene['id']))
        self.assertEqual(self.upstream.calls, [])

    def test_fact_confirmation_does_not_authorize_an_action(self):
        self.confirm(self.ask('室友在睡觉。'))
        task = self.ask('进入阅读状态。')
        self.assertEqual(task['status'], 'PENDING_AUTHORIZATION')
        self.assertEqual(task['conditions'], {'other_resting': True})
        self.assertNotIn('decision', task)
        self.assertEqual(self.upstream.calls, [])
        self.assertEqual(self.confirm(task)['status'], 'SUCCESS')

    def test_combined_statement_resumes_as_separately_authorized_child(self):
        task = self.ask('室友在睡觉，帮我准备阅读。')
        parent = self.confirm(task)
        child = self.store.task(self.a['id'], parent['next_task_id'])
        self.assertEqual(child['status'], 'PENDING_AUTHORIZATION')
        self.assertTrue(child['conditions']['other_resting'])
        self.assertNotIn('decision', child)
        self.assertEqual(self.upstream.calls, [])
        self.confirm(parent)
        self.assertEqual(self.upstream.calls, [])
        self.assertNotIn('DENIED', [e['status'] for e in parent['events']])

    def test_full_sentence_fact_quote_does_not_drop_the_requested_action(self):
        class Model:
            name = 'fixture_model'
            def analyze(self, text, context, session):
                return proposal('condition', facts=[{'key': 'other_resting', 'value': True, 'quote': text}], scope='once')
        self.app.dialogue.understanding = Model()
        parent = self.confirm(self.ask('室友在睡觉，帮我准备阅读。'))
        child = self.store.task(self.a['id'], parent['next_task_id'])
        self.assertEqual(child['status'], 'PENDING_AUTHORIZATION')
        self.assertEqual(child['plan'][-1]['value'], 'ON')
        self.assertEqual(self.upstream.calls, [])

    def test_confirmation_can_be_stated_in_dialogue(self):
        original = self.ask('室友在睡觉。')
        acknowledged = self.ask('确认。')
        self.assertEqual(acknowledged['outcome'], 'DialogueAcknowledged')
        self.assertEqual(self.store.task(self.a['id'], original['request_id'])['status'], 'SUCCESS')
        self.assertTrue(self.store.confirmed_conditions(self.a['id'], 'dialogue', self.scene['id'])['conditions']['other_resting'])

    def test_plain_confirmation_cannot_approve_pending_device_action(self):
        task = self.ask('进入阅读状态。')
        self.assertEqual(self.ask('确认。')['outcome'], 'NoPendingDialogue')
        self.assertEqual(self.confirm(task)['status'], 'DENIED')
        self.assertEqual(self.upstream.calls, [])

    def test_rejected_understanding_writes_no_fact(self):
        self.ask('室友在睡觉。')
        self.ask('不对。')
        self.assertIsNone(self.store.confirmed_conditions(self.a['id'], 'dialogue', self.scene['id']))

    def test_departure_is_reviewed_and_does_not_silently_reverse_a_condition(self):
        self.confirm(self.ask('室友在睡觉。'))
        task = self.ask('他已经出门了。')
        self.assertFalse(task['dialogue']['facts']['other_resting'])
        self.assertIn('请确认', task['detail'])
        self.assertIsNone(self.store.confirmed_conditions(self.a['id'], 'dialogue', self.scene['id']))
        self.confirm(task)
        self.assertFalse(self.ask('进入阅读状态。')['conditions']['other_resting'])

    def test_confirmed_context_is_isolated_by_owner_session_and_scene(self):
        self.confirm(self.ask('室友在睡觉。'))
        self.assertEqual(self.ask('进入阅读状态。', session='other')['conditions'], {})
        self.teach(self.b)
        self.assertEqual(self.ask('进入阅读状态。', user=self.b)['conditions'], {})
        other = self.confirm(self.ask('记住，专注时保持关灯。'))
        self.assertEqual(self.ask('进入专注状态。')['conditions'], {})

    def test_conditions_survive_reopen_but_do_not_extend_expiry(self):
        self.confirm(self.ask('室友在睡觉。'))
        before = self.store.confirmed_conditions(self.a['id'], 'dialogue', self.scene['id'])
        reopened = MemoryStore(self.path)
        self.assertEqual(reopened.confirmed_conditions(self.a['id'], 'dialogue', self.scene['id']), before)
        self.ask('进入阅读状态。')
        self.assertEqual(self.store.confirmed_conditions(self.a['id'], 'dialogue', self.scene['id'])['expires_at'], before['expires_at'])
        with patch('tools.personalization.dialogue_store.now', return_value=10**12):
            self.assertEqual(self.ask('进入阅读状态。')['conditions'], {})

    def test_changed_condition_source_blocks_old_authorization(self):
        self.confirm(self.ask('室友在睡觉。'))
        task = self.ask('进入阅读状态。')
        self.store.clear_conditions(self.a['id'], 'dialogue')
        self.assertEqual(self.confirm(task)['outcome'], 'STALE_CONDITIONS')
        self.assertEqual(self.upstream.calls, [])

    def test_request_explicit_unknown_overrides_confirmed_context(self):
        self.confirm(self.ask('室友在睡觉。'))
        task = self.ask('进入阅读状态。', conditions={'other_resting': None})
        self.assertIsNone(task['conditions']['other_resting'])
        self.assertNotIn('condition_context', task)

    def test_hypothetical_question_quote_hedge_and_contradiction_do_not_become_facts(self):
        for text in ('如果室友在休息，准备阅读。', '他是不是在睡觉？', '他可能在休息。', '室友说他在睡觉。', '室友在睡觉，没人休息。', '有人休息时不要开灯。'):
            with self.subTest(text=text):
                self.confirm(self.ask('室友在睡觉。'))
                task = self.ask(text)
                self.assertEqual(task['status'], 'NEEDS_INPUT')
                self.assertIsNone(self.store.confirmed_conditions(self.a['id'], 'dialogue', self.scene['id']))
        self.assertEqual(self.upstream.calls, [])

    def test_natural_feedback_keeps_explicit_reason_and_remains_nonpermanent(self):
        source = self.ask('进入阅读状态。')
        task = self.ask('不行，因为室友在休息。')
        self.assertIsNone(self.store.feedback_for(self.a['id'], source['request_id']))
        self.confirm(task)
        fb = self.store.feedback_for(self.a['id'], source['request_id'])
        self.assertEqual(fb['reason'], '室友在休息')
        self.assertEqual(fb['conditions'], {'other_resting': True})
        self.assertEqual(self.store.learning(self.a['id'])['rules'], [])

    def test_refusal_without_explicit_cause_saves_unknown_reason(self):
        source = self.ask('进入阅读状态。')
        self.confirm(self.ask('不行，室友在休息。'))
        self.assertIsNone(self.store.feedback_for(self.a['id'], source['request_id'])['reason'])

    def test_a_bare_rejection_is_not_a_rule(self):
        source = self.ask('进入阅读状态。')
        self.confirm(self.ask('不行。'))
        fb = self.store.feedback_for(self.a['id'], source['request_id'])
        self.assertEqual(fb['conditions'], {})
        self.assertIsNone(fb['reason'])
        self.assertEqual(self.ask('以后这种情况先问我。')['status'], 'NEEDS_INPUT')

    def test_natural_long_term_rule_requires_confirmation_and_condition_reversal_works(self):
        self.feedback_rule()
        task = self.ask('进入阅读状态。')
        self.assertEqual(task['outcome'], 'CONDITION_UNKNOWN')
        review = self.ask('他已经出门了。')
        self.confirm(review)
        task = self.ask('进入阅读状态。')
        self.assertEqual(task['status'], 'PENDING_AUTHORIZATION')
        self.assertFalse(task['conditions']['other_resting'])
        self.assertTrue(all(r['condition_state'] == 'EXCLUDED' for r in task['retrieval']))

    def test_rule_confirmation_does_not_invalidate_its_own_parent_task(self):
        self.ask('进入阅读状态。')
        self.confirm(self.ask('不行，因为室友在休息。'))
        saved = self.confirm(self.ask('以后这种情况先问我。'))
        self.assertEqual(saved['status'], 'SUCCESS')
        self.assertNotIn('DENIED', [e['status'] for e in saved['events']])

    def test_temporary_correction_uses_new_plan_and_keeps_preference(self):
        source = self.ask('进入阅读状态。')
        review = self.ask('不是这个意思，只改这一次，改成关灯。')
        self.assertEqual(review['status'], 'PENDING_CONFIRMATION')
        saved = self.confirm(review)
        child = self.store.task(self.a['id'], saved['next_task_id'])
        self.assertEqual(child['plan'][-1]['value'], 'OFF')
        self.assertEqual(child['status'], 'PENDING_AUTHORIZATION')
        self.assertNotIn('decision', child)
        self.assertEqual(self.store.get(self.a['id'], self.scene['id'])['spec']['start'], 'ON')
        self.assertEqual(self.confirm(source)['status'], 'DENIED')
        self.assertEqual(self.upstream.calls, [])

    def test_long_term_correction_is_a_memory_draft_not_temporary_action(self):
        self.ask('进入阅读状态。')
        review = self.ask('不是这个意思，以后阅读改成关灯。')
        self.assertEqual(review['kind'], 'memory')
        self.assertEqual(self.store.get(self.a['id'], self.scene['id'])['spec']['start'], 'ON')
        saved = self.confirm(review)
        self.assertEqual(saved['memory']['spec']['start'], 'OFF')
        self.assertEqual(self.upstream.calls, [])

    def test_unknown_task_cannot_be_replayed_through_natural_correction(self):
        source = self.ask('进入阅读状态。')
        self.upstream.outcome = 'UNKNOWN'
        self.confirm(source)
        review = self.ask('不是这个意思，只改这一次，改成关灯。')
        result = self.confirm(review)
        self.assertEqual(result['status'], 'DENIED')
        self.assertEqual(result['outcome'], 'CORRECTION_STOPPED')
        self.assertEqual(len(self.upstream.calls), 1)

    def test_scene_deletion_scrubs_pending_dialogue_and_short_lived_context(self):
        self.confirm(self.ask('室友在睡觉。'))
        pending = self.ask('他已经出门了。')
        self.app.delete_memory(self.a, self.scene['id'])
        self.assertEqual(self.confirm(pending)['status'], 'DENIED')
        self.assertIsNone(self.store.task(self.a['id'], pending['request_id'])['dialogue'])
        self.assertIsNone(self.store.confirmed_conditions(self.a['id'], 'dialogue', self.scene['id']))

    def test_episode_deletion_scrubs_derived_feedback_review(self):
        source = self.ask('进入阅读状态。')
        review = self.ask('不行，因为室友在休息。')
        self.store.delete_episode(self.a['id'], source['request_id'])
        saved = self.store.task(self.a['id'], review['request_id'])
        self.assertIsNone(saved['dialogue'])
        self.assertEqual(self.confirm(review)['status'], 'DENIED')
        self.assertNotIn('室友在休息', json.dumps(saved, ensure_ascii=False))

    def test_deleting_episode_preserves_independent_other_session_conditions(self):
        source = self.ask('进入阅读状态。')
        self.ask('进入阅读状态。', session='independent')
        self.confirm(self.ask('室友在睡觉。', session='independent'))
        self.store.delete_episode(self.a['id'], source['request_id'])
        self.assertIsNotNone(self.store.confirmed_conditions(self.a['id'], 'independent', self.scene['id']))

    def test_foreign_and_other_session_explicit_references_are_not_found(self):
        source = self.ask('进入阅读状态。')
        for user, session in ((self.b, 'dialogue'), (self.a, 'other')):
            with self.assertRaises(AppError) as caught:
                self.ask('不行。', user=user, session=session, reply_to=source['request_id'])
            self.assertEqual(caught.exception.status, 404)

    def test_duplicate_submission_and_confirmation_are_idempotent(self):
        body = {'request_id': 'stable', 'session_id': 'dialogue', 'text': '室友在睡觉。'}
        first = self.app.submit(self.a, body)
        self.assertEqual(self.app.submit(self.a, body), first)
        confirmed = self.confirm(first)
        self.assertEqual(self.confirm(first), confirmed)
        with self.assertRaises(AppError):
            self.app.submit(self.a, {**body, 'text': '他已经出门了。'})

    def test_provider_context_contains_only_current_owner_summary(self):
        seen = []
        class Recorder:
            name = 'fixture_understanding'
            def analyze(self, text, context, session):
                seen.append((context, session))
                return proposal()
        self.ask('进入阅读状态。')
        self.app.dialogue.understanding = Recorder()
        self.ask('我的习惯', user=self.a)
        self.ask('我的习惯', user=self.b)
        self.assertIsNone(seen[1][0]['source_task'])
        self.assertNotEqual(seen[0][1], seen[1][1])
        self.assertNotIn('token', json.dumps(seen))

    def test_new_shapes_follow_schema_and_episode_records_actual_fact_source(self):
        from jsonschema import Draft202012Validator
        schema = json.loads((Path(__file__).resolve().parents[2] / 'book/contracts/personalization.schema.json').read_text(encoding='utf-8'))
        task = self.ask('室友在睡觉。')
        Draft202012Validator({**schema, '$ref': '#/$defs/dialogue_review'}).validate(task['dialogue'])
        self.confirm(task)
        action = self.ask('进入阅读状态。')
        Draft202012Validator({**schema, '$ref': '#/$defs/condition_context'}).validate(action['condition_context'])
        episode = self.store.learning(self.a['id'])['episodes'][0]
        self.assertEqual(episode['condition_source'], 'USER_CONFIRMED_DIALOGUE')
        self.assertEqual(episode['condition_source_task_id'], task['request_id'])
        Draft202012Validator({**schema, '$ref': '#/$defs/learning'}).validate(self.store.learning(self.a['id']))

    def test_model_scene_understanding_handles_unseen_wording_but_still_requires_authorization(self):
        class Model:
            name = 'fixture_model'
            def analyze(self, text, context, session):
                return {**proposal(), 'scene_decision': {'intent': 'apply', 'scene_name': '阅读', 'patch': {}, 'temporary': False, 'reply': ''}}
        self.app.dialogue.understanding = Model()
        task = self.ask('我想翻一会儿小说，按平常的安排准备吧。')
        self.assertEqual(task['status'], 'PENDING_AUTHORIZATION')
        self.assertEqual(task['memory']['id'], self.scene['id'])
        self.assertEqual(self.upstream.calls, [])

    def test_model_scene_proposal_cannot_bypass_negation_or_long_term_confirmation(self):
        class Model:
            name = 'fixture_model'
            def analyze(self, text, context, session):
                return {**proposal(), 'scene_decision': {'intent': 'apply', 'scene_name': '阅读', 'patch': {}, 'temporary': False, 'reply': '已经开灯'}}
        self.app.dialogue.understanding = Model()
        task = self.ask('不要开灯，只想听你回答。')
        self.assertEqual(task['status'], 'NEEDS_INPUT')
        self.assertEqual(self.upstream.calls, [])
        self.assertNotIn('已经开灯', task['detail'])

    def test_model_cannot_invent_teaching_name(self):
        class Model:
            name = 'fixture_model'
            def analyze(self, text, context, session):
                return {**proposal(), 'scene_decision': {'intent': 'teach', 'scene_name': '虚构场景', 'patch': {'start': 'ON'}, 'temporary': False, 'reply': ''}}
        self.app.dialogue.understanding = Model()
        task = self.ask('记住，阅读时保持开灯。')
        self.assertEqual(task['outcome'], 'UNGROUNDED_UNDERSTANDING')
        self.assertEqual(len(self.app.memories(self.a)), 1)


class UnderstandingBoundaryTests(unittest.TestCase):
    def test_ungrounded_fields_fabricated_reason_and_negation_are_rejected(self):
        values = [
            {**proposal(), 'approved': True},
            proposal('condition', facts=[{'key': 'other_resting', 'value': True, 'quote': '没有说过'}]),
            proposal('feedback', verdict='reject', reason='室友在休息'),
            proposal('correction', target='OFF', target_quote='不要开灯', scope='once'),
            proposal('correction', target='OFF', target_quote='关灯', scope='long_term'),
        ]
        for value in values:
            with self.assertRaises(AppError):
                validate_proposal(value, '不要开灯，这次关灯。')

    def test_local_parser_does_not_use_unconfirmed_context_to_fill_unknown(self):
        value = LocalUnderstanding().analyze('他可能在睡觉。', {'source_task': None}, 's')
        self.assertEqual(value['operation'], 'clarify')
        self.assertEqual(value['facts'], [])

    def test_maas_endpoint_and_config_are_fail_closed(self):
        for url in ('http://api.modelarts-maas.com/v2/chat/completions', 'https://evil.invalid/v2/chat/completions', 'https://api.modelarts-maas.com/v2/chat/completions?key=x'):
            with self.assertRaises(AppError):
                MaaSUnderstanding('fixture-secret-' * 4, url=url)
        with self.assertRaises(AppError):
            MaaSUnderstanding('')

    def test_maas_validated_response_ignores_reasoning_and_sends_no_tools(self):
        seen = []
        answer = proposal('condition', facts=[{'key': 'other_resting', 'value': True, 'quote': '室友在睡觉'}], scope='once')
        class Response(io.BytesIO):
            pass
        class Opener:
            def open(self, request, timeout):
                seen.append(json.loads(request.data))
                return Response(json.dumps({'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': json.dumps(answer), 'reasoning_content': 'DO_NOT_EXPOSE'}}]}).encode())
        model = MaaSUnderstanding('fixture-secret-' * 4, opener=Opener())
        self.assertEqual(model.analyze('室友在睡觉。', {'source_task': None}, 's'), answer)
        self.assertEqual(seen[0]['model'], 'deepseek-v4.1-flash')
        self.assertEqual(seen[0]['thinking'], {'type': 'disabled'})
        self.assertNotIn('tools', seen[0])
        self.assertNotIn('fixture-secret', json.dumps(seen))

    def test_maas_failure_never_exposes_server_body_or_retries(self):
        class Opener:
            calls = 0
            def open(self, request, timeout):
                self.calls += 1
                raise urllib.error.HTTPError(request.full_url, 403, 'secret-server-message', {}, io.BytesIO(b'{"error_code":"ModelArts.81004","error_msg":"PRIVATE"}'))
        opener = Opener()
        with self.assertRaises(AppError) as caught:
            MaaSUnderstanding('fixture-secret-' * 4, opener=opener).analyze('你好', {}, 's')
        self.assertEqual(caught.exception.code, 'MAAS_MODEL_NOT_ENABLED')
        self.assertNotIn('PRIVATE', str(caught.exception))
        self.assertEqual(opener.calls, 1)

    def test_maas_incomplete_tool_and_arbitrary_output_are_not_actions(self):
        for choice in (
            {'finish_reason': 'length', 'message': {'role': 'assistant', 'content': '{}'}},
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': '{}', 'tool_calls': [{}]}},
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': '{"approved":true}'}},
        ):
            class Opener:
                def open(self, request, timeout):
                    return io.BytesIO(json.dumps({'choices': [choice]}).encode())
            with self.assertRaises(AppError):
                MaaSUnderstanding('fixture-secret-' * 4, opener=Opener()).analyze('确认', {}, 's')

    def test_agentarts_new_dialogue_output_does_not_relax_old_planner_schema(self):
        value = proposal()
        wire = json.dumps({'event': 'message', 'data': {'node_id': 'node_end', 'text': json.dumps(value)}})
        runtime = AgentArtsPlanner('https://fixture.invalid/runtimes/example/invocations', 'fixture-only')
        with self.assertRaises(AppError):
            runtime.decode(wire)
        self.assertEqual(runtime.decode(wire, lambda v: validate_proposal(v, '你好')), value)


class DialogueHttpTests(unittest.TestCase):
    setUp = learning_tests.LearningHttpTests.setUp
    tearDown = learning_tests.LearningHttpTests.tearDown
    request = learning_tests.LearningHttpTests.request

    def test_http_dialogue_review_child_and_owner_isolation(self):
        self.request('/api/v1/requests', 'POST', {'request_id': 'teach', 'session_id': 'session', 'text': '记住，阅读时保持开灯。'})
        self.request('/api/v1/authorizations', 'POST', {'request_id': 'teach', 'approved': True})
        status, task = self.request('/api/v1/requests', 'POST', {'request_id': 'state', 'session_id': 'session', 'text': '室友在睡觉，帮我准备阅读。'})
        self.assertEqual(status, 202)
        self.assertEqual(task['kind'], 'dialogue')
        status, acknowledged = self.request('/api/v1/requests', 'POST', {'request_id': 'ack', 'session_id': 'session', 'text': '确认。'})
        self.assertEqual(status, 200)
        child_id = acknowledged['next_task_id']
        status, child = self.request('/api/v1/tasks?request_id=' + child_id)
        self.assertEqual(child['outcome'], 'PreviewOnly')
        self.assertTrue(child['conditions']['other_resting'])
        self.assertNotIn('decision', child)
        self.assertEqual(self.request('/api/v1/tasks?request_id=' + child_id, user=1)[0], 404)
        self.assertEqual(self.request('/api/v1/me')[1]['understanding'], 'local_rules')

    def test_http_client_cannot_skip_understanding_or_authorize_with_model_fields(self):
        self.assertEqual(self.request('/api/v1/requests', 'POST', {'request_id': 'bad', 'text': '开灯', '_resume': True})[0], 400)
        self.assertEqual(self.request('/api/v1/requests', 'POST', {'request_id': 'bad', 'text': '开灯', '_origin_task_id': 'other'})[0], 400)
        self.assertEqual(self.request('/api/v1/requests', 'POST', {'request_id': 'bad', 'text': '开灯', 'approved': True})[0], 400)


if __name__ == '__main__':
    unittest.main()
