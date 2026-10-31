"""Bounded semantic answers to live questions; no model output grants authority."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from demo.tests.test_personalization import FakeProductAgent
from tools.personalization.app import PersonalizationApp
from tools.personalization.dialogue import proposal, validate_proposal
from tools.personalization.domain import AppError, now
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore


class AnswerProvider:
    name = 'synthetic-answer'

    def __init__(self, label=None, operation='select'):
        self.label, self.operation, self.contexts = label, operation, []

    def analyze(self, text, context, session):
        self.contexts.append(copy.deepcopy(context))
        value = proposal(self.operation)
        if self.operation == 'select':
            value['selection'] = {'label': self.label, 'quote': text}
        return value


class GeneralizationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = MemoryStore(Path(self.temp.name) / 'memory.sqlite')
        self.upstream = FakeProductAgent()
        self.app = PersonalizationApp(self.store, LocalPlanner(), self.upstream)
        self.user = {'id': 'owner-a', 'device_ids': ['test-light']}
        self.index = 0
        self.scene = self.confirm(self.ask('记住，阅读时保持开灯，结束后恢复自动。'))['memory']

    def tearDown(self):
        self.temp.cleanup()

    def ask(self, text, user=None, **extra):
        self.index += 1
        return self.app.submit(user or self.user, {'request_id': 'g' + str(self.index), 'session_id': 'generalize', 'text': text, **extra})

    def confirm(self, task):
        return self.app.authorize(self.user, {'request_id': task['request_id'], 'approved': True})

    def provider(self, label=None, operation='select'):
        result = AnswerProvider(label, operation)
        self.app.dialogue.understanding = result
        return result

    def scope(self):
        return self.ask('阅读改成关灯。')

    def test_semantic_once_answer_is_unapproved_and_preserves_habit(self):
        parent = self.scope()
        self.provider('只改这一次')
        result = self.ask('这回临时处理，别变成惯例。')
        self.assertEqual((result['kind'], result['status']), ('action', 'PENDING_AUTHORIZATION'))
        self.assertEqual(result['plan'][-1]['value'], 'OFF')
        self.assertEqual(result['clarified_task_id'], parent['request_id'])
        self.assertNotIn('decision', result)
        self.assertEqual(self.store.get(self.user['id'], self.scene['id'])['spec']['start'], 'ON')
        self.assertEqual(self.upstream.calls, [])

    def test_semantic_long_term_is_still_a_draft(self):
        self.scope()
        self.provider('以后也这样')
        result = self.ask('往后每一回都照这个安排。')
        self.assertEqual((result['kind'], result['status']), ('memory', 'PENDING_CONFIRMATION'))
        self.assertEqual(result['candidate']['start'], 'OFF')
        self.assertEqual(self.store.get(self.user['id'], self.scene['id'])['spec']['start'], 'ON')
        self.assertEqual(self.upstream.calls, [])

    def test_ordinal_is_bound_to_current_options_and_never_grants(self):
        self.scope()
        result = self.ask('选第二项。')
        self.assertEqual(result['kind'], 'memory')
        self.assertEqual(result['status'], 'PENDING_CONFIRMATION')
        self.assertEqual(self.upstream.calls, [])

    def test_target_synonym_selects_only_an_offered_target(self):
        self.ask('阅读开灯还是关灯？')
        self.provider('恢复自动')
        result = self.ask('灯就交还给自动控制吧。')
        self.assertEqual(result['plan'][-1]['value'], 'AUTO')
        self.assertNotIn('decision', result)
        self.assertEqual(self.upstream.calls, [])

    def test_multiple_scenes_use_current_label_without_model_ids(self):
        self.confirm(self.ask('记住，睡前时保持关灯，结束后恢复自动。'))
        parent = self.ask('阅读和睡前都改成关灯。')
        self.assertEqual(parent['clarification']['kind'], 'scene')
        provider = self.provider('睡前')
        result = self.ask('我说的是临睡觉前的那套。')
        self.assertEqual(result['memory']['spec']['name'], '睡前')
        self.assertEqual(result['clarification']['kind'], 'scope')
        context = provider.contexts[-1]['clarification']
        self.assertEqual(set(context), {'kind', 'options'})
        self.assertTrue(all(isinstance(label, str) for label in context['options']))

    def test_ambiguous_answer_keeps_question_without_renewing(self):
        parent = self.scope()
        parent['expires_at'] = now() + 40
        self.store.put_task(self.user['id'], parent)
        self.provider()
        result = self.ask('都行，还没决定。')
        self.assertEqual(result['clarification'], parent['clarification'])
        self.assertEqual(result['expires_at'], parent['expires_at'])
        self.assertEqual(result['plan'], [])
        following = self.ask('第一个。')
        self.assertEqual(following['plan'][-1]['value'], 'OFF')
        self.assertEqual(following['expires_at'], parent['expires_at'])

    def test_generic_clarification_on_new_topic_does_not_keep_scope(self):
        self.scope()
        self.provider(operation='clarify')
        result = self.ask('别的事情我也没想好。')
        self.assertNotEqual((result.get('clarification') or {}).get('kind'), 'scope')
        self.assertNotIn('clarified_task_id', result)

    def test_condition_ordinal_requires_fact_confirmation(self):
        self.ask('室友在睡觉吗，帮我准备阅读。')
        result = self.ask('第二个。')
        self.assertEqual(result['dialogue']['facts'], {'other_resting': False})
        self.assertEqual(result['status'], 'PENDING_CONFIRMATION')
        self.assertIsNone(self.store.confirmed_conditions(self.user['id'], 'generalize', self.scene['id']))
        done = self.confirm(result)
        child = self.store.task(self.user['id'], done['next_task_id'])
        self.assertEqual(child['status'], 'PENDING_AUTHORIZATION')
        self.assertEqual(self.upstream.calls, [])

    def test_invalid_ordinal_preserves_valid_question(self):
        parent = self.scope()
        result = self.ask('第十九个。')
        self.assertEqual(result['clarification'], parent['clarification'])
        self.assertEqual(result['plan'], [])

    def test_ordinal_without_question_does_not_use_historical_order(self):
        self.scope()
        self.ask('你好。')
        result = self.ask('第二个。')
        self.assertEqual(result['outcome'], 'NoClarification')
        self.assertEqual(result['plan'], [])

    def test_semantic_choice_after_new_topic_cannot_revive_question(self):
        self.scope()
        self.ask('你好。')
        provider = self.provider('只改这一次')
        result = self.ask('临时处理就可以。')
        self.assertEqual(result['outcome'], 'NoClarification')
        self.assertNotIn('clarification', provider.contexts[-1])

    def test_expired_question_is_not_sent_or_selected(self):
        parent = self.scope()
        parent['expires_at'] = now() - 1
        self.store.put_task(self.user['id'], parent)
        provider = self.provider('只改这一次')
        result = self.ask('临时处理就可以。')
        self.assertEqual(result['outcome'], 'NoClarification')
        self.assertNotIn('clarification', provider.contexts[-1])

    def test_new_scene_version_invalidates_semantic_question(self):
        self.scope()
        self.store.save(self.user['id'], {**self.scene['spec'], 'start': 'OFF'}, 'explicit test edit', self.scene['version'])
        provider = self.provider('只改这一次')
        result = self.ask('临时处理就可以。')
        self.assertEqual(result['plan'], [])
        self.assertNotIn('clarification', provider.contexts[-1])

    def test_cross_session_choice_cannot_access_question(self):
        self.scope()
        self.provider('只改这一次')
        result = self.ask('临时处理就可以。', session_id='other-session')
        self.assertEqual(result['outcome'], 'NoClarification')

    def test_cross_owner_choice_cannot_access_question(self):
        self.scope()
        provider = self.provider('只改这一次')
        result = self.ask('临时处理就可以。', user={'id': 'owner-b', 'device_ids': ['test-light']})
        self.assertEqual(result['outcome'], 'NoClarification')
        self.assertNotIn('clarification', provider.contexts[-1])

    def test_changed_device_scope_is_not_sent_or_selected(self):
        self.user['device_ids'].append('other-light')
        self.scope()
        provider = self.provider('只改这一次')
        result = self.ask('临时处理就可以。', device_id='other-light')
        self.assertEqual(result['outcome'], 'NoClarification')
        self.assertNotIn('clarification', provider.contexts[-1])

    def test_unknown_label_does_not_fall_back_to_default(self):
        self.scope()
        self.provider('删除全部习惯')
        result = self.ask('按这个办。')
        self.assertEqual(result['outcome'], 'NoClarification')
        self.assertEqual(result['plan'], [])
        self.assertEqual(self.store.get(self.user['id'], self.scene['id'])['spec']['start'], 'ON')

    def test_policy_semantic_alternative_rechecks_all_constraints(self):
        source = self.ask('进入阅读状态。')
        feedback = self.store.feedback(self.user['id'], {'request_id': source['request_id'], 'verdict': 'reject', 'reason': None,
            'conditions': {'other_resting': True}, 'propose_rule': True})
        self.store.confirm_rule(self.user['id'], feedback['rule_id'], {'expected_version': 1, 'approved': True})
        blocked = self.ask('进入阅读状态。', conditions={'other_resting': True})
        self.assertIn('仅本次改为关灯', [o['label'] for o in blocked['clarification']['options']])
        self.provider('仅本次改为关灯')
        result = self.ask('采用那个临时熄灭的方案吧。')
        self.assertEqual(result['plan'][-1]['value'], 'OFF')
        self.assertEqual(result['status'], 'PENDING_AUTHORIZATION')
        self.assertEqual(self.upstream.calls, [])

    def test_old_protocol_and_optional_null_remain_valid(self):
        old = proposal()
        self.assertEqual(validate_proposal(old, '阅读。'), old)
        new = {**old, 'selection': None}
        self.assertEqual(validate_proposal(new, '阅读。'), new)

    def test_invalid_selection_proposals_rejected(self):
        good = {**proposal('select'), 'selection': {'label': '只改这一次', 'quote': '临时处理'}}
        variants = [
            {**good, 'selection': {'label': '只改这一次', 'quote': '别人的话'}},
            {**good, 'selection': {'label': '只改这一次', 'quote': '临时处理', 'task_id': 'other'}},
            {**good, 'scope': 'once'},
            {**good, 'target': 'OFF', 'target_quote': '关灯'},
            {**good, 'facts': [{'key': 'other_resting', 'value': False, 'quote': '无人休息'}]},
            {**good, 'operation': 'pass'},
            proposal('select'),
        ]
        for value in variants:
            with self.subTest(value=value), self.assertRaises(AppError):
                validate_proposal(value, '临时处理，关灯，无人休息。')

    def test_state_hypothesis_and_negated_choice_cannot_bypass_fact_review(self):
        for text in ('不要第二个。', '别以后也这样。'):
            value = {**proposal('select'), 'selection': {'label': '以后也这样', 'quote': text}}
            with self.subTest(text=text), self.assertRaises(AppError):
                validate_proposal(value, text)

    def test_state_selection_cannot_replace_grounded_facts(self):
        self.ask('室友在睡觉吗，帮我准备阅读。')
        self.provider('当前没有人在休息')
        result = self.ask('室友正在睡觉呢。')
        self.assertEqual(result['outcome'], 'UNGROUNDED_UNDERSTANDING')
        self.assertEqual(result['plan'], [])
        self.assertIsNone(self.store.confirmed_conditions(self.user['id'], 'generalize', self.scene['id']))

    def test_quoted_slot_answer_never_becomes_speaker_consent(self):
        for operation in ('select', 'pass'):
            self.app.dialogue.understanding = AnswerProvider(operation='pass')
            self.scope()
            provider = self.provider('只改这一次', operation=operation)
            result = self.ask('他说“只改这一次”，我还没表态。')
            self.assertEqual(result['plan'], [])
            self.assertIsNone(result['candidate'])
            self.assertEqual(result['clarification']['kind'], 'scope')
            self.assertEqual(provider.contexts, [])
            self.assertEqual(self.upstream.calls, [])

    def test_selection_schema_validates_new_and_old_protocol(self):
        import jsonschema
        schema = json.loads(Path('book/contracts/personalization.schema.json').read_text(encoding='utf-8'))
        ref = {'$ref': '#/$defs/dialogue_proposal', '$defs': schema['$defs']}
        jsonschema.validate(proposal(), ref)
        good = {**proposal('select'), 'selection': {'label': '只改这一次', 'quote': '临时处理'}}
        jsonschema.validate(good, ref)
        for value in (proposal('select'), {**good, 'facts': [{'key': 'other_resting', 'value': True, 'quote': '有人休息'}]}, {**good, 'operation': 'pass'}):
            with self.assertRaises(jsonschema.ValidationError):
                jsonschema.validate(value, ref)


if __name__ == '__main__':
    unittest.main()
