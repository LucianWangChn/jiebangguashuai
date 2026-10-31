"""Evidence-based review, condition reversal and overlapping bilateral constraints."""
import json
import tempfile
import unittest
from pathlib import Path

from demo.tests.test_personalization import FakeProductAgent
from tools.personalization.app import PersonalizationApp
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore


class ReasoningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = MemoryStore(Path(self.temp.name) / 'agent.sqlite')
        self.upstream = FakeProductAgent()
        self.app = PersonalizationApp(self.store, LocalPlanner(), self.upstream)
        self.a = {'id': 'user-a', 'device_ids': ['test-light']}
        self.b = {'id': 'user-b', 'device_ids': ['test-light']}
        self.c = {'id': 'user-c', 'device_ids': ['test-light']}
        self.app.identity_catalog = {u['id']: u for u in (self.a, self.b, self.c)}
        self.counter = 0
        self.scene = self.confirm(self.ask('记住，阅读时保持开灯，结束后恢复自动。'))['memory']

    def tearDown(self):
        self.temp.cleanup()

    def ask(self, text, user=None, session='reasoning', **extra):
        self.counter += 1
        return self.app.submit(user or self.a, {'request_id': 'r' + str(self.counter), 'session_id': session, 'text': text, **extra})

    def confirm(self, task):
        return self.app.authorize(self.a, {'request_id': task['request_id'], 'approved': True})

    def choose(self, parent, option, **extra):
        value = next(o for o in parent['clarification']['options'] if o['id'] == option)
        return self.ask(value['label'], clarification={'request_id': parent['request_id'], 'option_id': option}, **extra)

    def rule(self, confirmed=True, target='ON'):
        text = '进入阅读状态。' if target == 'ON' else '这次阅读先关灯，不改习惯。'
        source = self.ask(text)
        fb = self.store.feedback(self.a['id'], {'request_id': source['request_id'], 'verdict': 'reject', 'reason': None,
            'conditions': {'other_resting': True}, 'propose_rule': True})
        if confirmed:
            self.store.confirm_rule(self.a['id'], fb['rule_id'], {'expected_version': 1, 'approved': True})
        return fb['rule_id']

    def agreement(self, peer, target):
        rel = self.app.propose_relationship(self.a, {'peer_id': peer['id'], 'kind': 'roommate', 'space_name': '共同空间',
            'device_id': 'test-light', 'ttl_seconds': 3600})
        self.store.consent_relationship(peer['id'], rel['id'], {'expected_version': 1})
        agreement = self.store.propose_agreement(self.a['id'], rel['id'], {'blocked_target': target, 'conditions': {'other_resting': True}})
        self.store.consent_agreement(peer['id'], agreement['id'], {'expected_version': 1})
        return rel

    def blocked(self, value=True):
        return self.ask('进入阅读状态。', conditions={'other_resting': value} if value is not None else {})

    def test_unknown_condition_does_not_offer_a_guessed_alternative(self):
        self.rule()
        task = self.blocked(None)
        self.assertEqual(task['outcome'], 'CONDITION_UNKNOWN')
        self.assertEqual({o['id'] for o in task['clarification']['options']}, {'review_condition', 'cancel'})
        self.assertIn('MISSING_CONDITION', {r['reason_code'] for r in task['retrieval']})
        self.assertEqual(self.upstream.calls, [])

    def test_matched_rule_explains_evidence_and_off_tradeoff(self):
        self.rule()
        task = self.blocked()
        self.assertIn('你确认的条件规律', task['detail'])
        self.assertIn('偏离原灯光目标', task['detail'])
        self.assertIn('once_off', {o['id'] for o in task['clarification']['options']})
        self.assertEqual(self.upstream.calls, [])

    def test_unconfirmed_feedback_is_reference_not_a_reason_to_freeze(self):
        self.rule(confirmed=False)
        task = self.blocked()
        self.assertEqual(task['status'], 'PENDING_AUTHORIZATION')
        self.assertNotIn('clarification', task)
        self.assertTrue(all(r['reason_code'] == 'UNCONFIRMED_REFERENCE' for r in task['retrieval']))

    def test_changed_condition_excludes_previously_confirmed_experience(self):
        self.rule()
        task = self.blocked(False)
        self.assertEqual(task['status'], 'PENDING_AUTHORIZATION')
        self.assertTrue(all(r['reason_code'] == 'CONDITION_DIFFERS' for r in task['retrieval']))

    def test_different_target_is_distinguished_from_different_condition(self):
        self.rule()
        task = self.ask('这次阅读先关灯，不改习惯。', conditions={'other_resting': True})
        self.assertEqual(task['status'], 'PENDING_AUTHORIZATION')
        self.assertTrue(all(r['reason_code'] == 'TARGET_DIFFERS' for r in task['retrieval']))

    def test_review_confirm_replans_original_request_with_new_fact(self):
        self.rule()
        question = self.choose(self.blocked(None), 'review_condition')
        self.assertEqual(question['clarification']['kind'], 'condition')
        review = self.choose(question, 'awake')
        self.assertEqual(review['status'], 'PENDING_CONFIRMATION')
        self.assertIsNone(self.store.confirmed_conditions(self.a['id'], 'reasoning', self.scene['id']))
        child = self.store.task(self.a['id'], self.confirm(review)['next_task_id'])
        self.assertEqual(child['plan'][-1]['value'], 'ON')
        self.assertFalse(child['conditions']['other_resting'])
        self.assertEqual(child['status'], 'PENDING_AUTHORIZATION')
        self.assertNotIn('decision', child)
        self.assertEqual(self.upstream.calls, [])

    def test_natural_fact_answer_continues_only_the_current_policy_question(self):
        self.rule()
        self.blocked(None)
        review = self.ask('现在没有人在休息了。')
        child = self.store.task(self.a['id'], self.confirm(review)['next_task_id'])
        self.assertFalse(child['conditions']['other_resting'])
        self.assertEqual(child['status'], 'PENDING_AUTHORIZATION')

    def test_unrelated_topic_does_not_resurrect_blocked_goal_from_history(self):
        self.rule()
        self.blocked(None)
        self.ask('你好。')
        saved = self.confirm(self.ask('现在没有人在休息了。'))
        self.assertNotIn('next_task_id', saved)

    def test_once_off_is_a_new_unapproved_plan_not_a_preference_update(self):
        self.rule()
        old = self.blocked()
        new = self.choose(old, 'once_off')
        self.assertEqual(new['plan'][-1]['value'], 'OFF')
        self.assertTrue(new['conditions']['other_resting'])
        self.assertEqual(new['status'], 'PENDING_AUTHORIZATION')
        self.assertNotIn('decision', new)
        self.assertEqual(self.store.get(self.a['id'], self.scene['id'])['spec']['start'], 'ON')
        self.assertEqual(self.upstream.calls, [])

    def test_three_people_overlapping_agreements_do_not_get_bypassed(self):
        self.agreement(self.b, 'ON')
        self.agreement(self.c, 'OFF')
        task = self.blocked()
        self.assertNotIn('once_off', {o['id'] for o in task['clarification']['options']})
        self.assertEqual(task['outcome'], 'CONFIRMED_CONSTRAINT')
        self.assertIn('双方确认的共同约定', task['detail'])
        self.assertEqual(self.upstream.calls, [])

    def test_off_alternative_is_also_checked_against_personal_rules(self):
        self.rule(target='OFF')
        self.rule()
        task = self.blocked()
        self.assertNotIn('once_off', {o['id'] for o in task['clarification']['options']})

    def test_cancel_review_never_changes_preference_or_rule(self):
        self.rule()
        old = self.blocked()
        result = self.choose(old, 'cancel')
        self.assertEqual(result['outcome'], 'ConversationCancelled')
        self.assertEqual(self.store.task(self.a['id'], old['request_id'])['status'], 'DENIED')
        self.assertEqual(self.store.get(self.a['id'], self.scene['id'])['spec']['start'], 'ON')
        self.assertEqual(self.ask('继续。')['outcome'], 'NoActiveGoal')
        self.assertEqual(self.upstream.calls, [])

    def test_changed_policy_rejects_old_review_option(self):
        self.rule()
        parent = self.blocked()
        self.agreement(self.c, 'OFF')
        self.assertEqual(self.choose(parent, 'once_off')['outcome'], 'STALE_POLICY')
        self.assertEqual(self.upstream.calls, [])

    def test_stale_confirmed_condition_source_cannot_be_copied_to_new_plan(self):
        self.rule()
        self.confirm(self.ask('室友在睡觉。'))
        parent = self.ask('进入阅读状态。')
        self.store.clear_conditions(self.a['id'], 'reasoning')
        self.assertEqual(self.choose(parent, 'once_off')['outcome'], 'STALE_CONDITIONS')
        self.assertEqual(self.upstream.calls, [])

    def test_review_prompt_validates_old_context_then_clears_it(self):
        self.rule()
        self.confirm(self.ask('室友在睡觉。'))
        parent = self.ask('进入阅读状态。')
        question = self.choose(parent, 'review_condition')
        self.assertEqual(question['clarification']['kind'], 'condition')
        self.assertIsNone(self.store.confirmed_conditions(self.a['id'], 'reasoning', self.scene['id']))

    def test_explanation_is_based_on_the_actual_source_comparisons(self):
        self.agreement(self.b, 'ON')
        self.blocked(None)
        result = self.ask('为什么不直接按我的习惯来？')
        self.assertEqual(result['outcome'], 'PlanExplanation')
        self.assertIn('双方确认的共同约定', result['detail'])
        self.assertIn('当前条件未知', result['detail'])
        self.assertEqual(self.upstream.calls, [])

    def test_review_choices_cannot_cross_owner_session_or_device(self):
        self.rule()
        parent = self.blocked()
        self.assertEqual(self.choose(parent, 'once_off', user=self.b)['outcome'], 'STALE_CLARIFICATION')
        self.assertEqual(self.choose(parent, 'once_off', session='different')['outcome'], 'STALE_CLARIFICATION')
        self.a['device_ids'].append('other-light')
        self.assertEqual(self.choose(parent, 'once_off', device_id='other-light')['outcome'], 'STALE_CLARIFICATION')

    def test_private_peer_scene_never_appears_in_review(self):
        private = self.ask('记住，私人日记时保持关灯。', user=self.b)
        self.app.authorize(self.b, {'request_id': private['request_id'], 'approved': True})
        self.agreement(self.b, 'ON')
        task = self.blocked()
        self.assertNotIn('私人日记', json.dumps(task, ensure_ascii=False))

    def test_review_and_target_goal_shapes_match_schema(self):
        from jsonschema import Draft202012Validator
        schema = json.loads((Path(__file__).resolve().parents[2] / 'book/contracts/personalization.schema.json').read_text(encoding='utf-8'))
        self.rule()
        task = self.blocked()
        Draft202012Validator({**schema, '$ref': '#/$defs/clarification'}).validate(task['clarification'])
        for row in task['retrieval']:
            Draft202012Validator({**schema, '$ref': '#/$defs/retrieval'}).validate(row)
        question = self.choose(task, 'review_condition')
        Draft202012Validator({**schema, '$ref': '#/$defs/requested_goal'}).validate(question['requested_goal'])

    def test_relationship_withdrawal_clears_derived_review_goal(self):
        relation = self.agreement(self.b, 'ON')
        parent = self.blocked(None)
        question = self.choose(parent, 'review_condition')
        self.assertIn('requested_goal', question)
        self.store.delete_relationship(self.b['id'], relation['id'])
        old = self.store.task(self.a['id'], question['request_id'])
        self.assertIsNone(old['requested_goal'])
        self.assertIsNone(old['clarification'])
        self.assertEqual(self.ask('继续。')['outcome'], 'NoActiveGoal')
        self.assertEqual(self.upstream.calls, [])

    def test_expired_review_is_not_a_fresh_alternative_request(self):
        self.rule()
        parent = self.blocked()
        parent['expires_at'] = 1
        self.store.put_task(self.a['id'], parent)
        self.assertEqual(self.choose(parent, 'once_off')['outcome'], 'STALE_CLARIFICATION')
        self.assertEqual(self.upstream.calls, [])


if __name__ == '__main__':
    unittest.main()
