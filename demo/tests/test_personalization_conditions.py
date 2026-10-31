"""People, quantifiers and current-time boundaries for one existing condition."""
import tempfile
import unittest
from pathlib import Path

from demo.tests.test_personalization import FakeProductAgent
from tools.personalization.app import PersonalizationApp
from tools.personalization.dialogue import proposal
from tools.personalization.domain import AppError
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore


class ProposedFact:
    name = 'synthetic-fact'

    def __init__(self, quote, value):
        self.quote, self.value = quote, value

    def analyze(self, text, context, session):
        return proposal('condition', facts=[{'key': 'other_resting', 'value': self.value, 'quote': self.quote}])


class ConditionScopeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = MemoryStore(Path(self.temp.name) / 'memory.sqlite')
        self.upstream = FakeProductAgent()
        self.app = PersonalizationApp(self.store, LocalPlanner(), self.upstream)
        self.user = {'id': 'condition-owner', 'device_ids': ['test-light']}
        self.index = 0
        self.scene = self.confirm(self.ask('记住，阅读时保持开灯，结束后恢复自动。'))['memory']

    def tearDown(self):
        self.temp.cleanup()

    def ask(self, text, **extra):
        self.index += 1
        return self.app.submit(self.user, {'request_id': 'c' + str(self.index), 'session_id': 'conditions', 'text': text, **extra})

    def confirm(self, task):
        return self.app.authorize(self.user, {'request_id': task['request_id'], 'approved': True})

    def assert_unknown(self, task):
        self.assertEqual(task['status'], 'NEEDS_INPUT')
        self.assertEqual(task['plan'], [])
        self.assertNotIn('dialogue', task)
        self.assertEqual(task['clarification']['kind'], 'condition')
        self.assertIsNone(self.store.confirmed_conditions(self.user['id'], 'conditions', self.scene['id']))
        self.assertEqual(self.upstream.calls, [])

    def test_self_awake_does_not_prove_others_awake(self):
        self.assert_unknown(self.ask('我已经醒了。'))

    def test_individual_awake_does_not_prove_everyone_awake(self):
        self.assert_unknown(self.ask('室友已经醒了。'))

    def test_self_rest_is_not_other_rest(self):
        self.assert_unknown(self.ask('我在休息。'))

    def test_self_awake_and_other_rest_are_compatible(self):
        task = self.ask('我醒了，但室友还在睡觉。')
        self.assertEqual(task['dialogue']['facts'], {'other_resting': True})
        self.assertEqual(task['status'], 'PENDING_CONFIRMATION')
        self.assertEqual(self.upstream.calls, [])

    def test_one_other_awake_does_not_cancel_another_resting(self):
        task = self.ask('室友醒了，不过家人仍在休息。')
        self.assertEqual(task['dialogue']['facts'], {'other_resting': True})

    def test_explicit_global_awake_is_only_a_review(self):
        task = self.ask('现在大家都醒着了。')
        self.assertEqual(task['dialogue']['facts'], {'other_resting': False})
        self.assertIsNone(self.store.confirmed_conditions(self.user['id'], 'conditions', self.scene['id']))

    def test_global_contradiction_keeps_unknown(self):
        self.assert_unknown(self.ask('现在没有人在休息，但室友在睡觉。'))

    def test_historical_only_is_unknown(self):
        self.assert_unknown(self.ask('刚才室友在睡觉。'))

    def test_explicit_present_can_replace_past_in_same_turn(self):
        task = self.ask('刚才室友在睡觉，现在没有人在休息。')
        self.assertEqual(task['dialogue']['facts'], {'other_resting': False})
        self.assertNotIn('刚才', task['dialogue']['quotes'][0])

    def test_provider_false_individual_cannot_expand_to_global(self):
        self.app.dialogue.understanding = ProposedFact('室友醒了', False)
        self.assert_unknown(self.ask('室友醒了，帮我准备阅读。'))

    def test_provider_cannot_drop_counterexample_by_short_quote(self):
        self.app.dialogue.understanding = ProposedFact('没有人在休息', False)
        self.assert_unknown(self.ask('现在没有人在休息，但室友在睡觉。'))

    def test_provider_cannot_hide_historical_prefix(self):
        self.app.dialogue.understanding = ProposedFact('室友在睡觉', True)
        self.assert_unknown(self.ask('刚才室友在睡觉。'))

    def test_provider_self_rest_cannot_create_other_fact(self):
        self.app.dialogue.understanding = ProposedFact('我在休息', True)
        self.assert_unknown(self.ask('我在休息。'))

    def test_unknown_scope_preserves_only_explicit_current_request(self):
        self.app.dialogue.understanding = ProposedFact('室友醒了', False)
        parent = self.ask('室友醒了，帮我准备阅读。')
        self.assert_unknown(parent)
        self.assertEqual(parent['requested_goal']['scene_id'], self.scene['id'])
        option = next(o for o in parent['clarification']['options'] if o['id'] == 'awake')
        reviewed = self.ask(option['label'], clarification={'request_id': parent['request_id'], 'option_id': option['id']})
        done = self.confirm(reviewed)
        child = self.store.task(self.user['id'], done['next_task_id'])
        self.assertEqual(child['status'], 'PENDING_AUTHORIZATION')
        self.assertEqual(child['plan'][-1]['value'], 'ON')
        self.assertNotIn('decision', child)
        self.assertEqual(self.upstream.calls, [])

    def test_hypothetical_does_not_queue_a_goal(self):
        task = self.ask('要是大家都醒着，帮我准备阅读。')
        self.assert_unknown(task)
        self.assertNotIn('requested_goal', task)

    def test_new_awake_wording_clears_old_confirmation_before_provider_failure(self):
        self.confirm(self.ask('室友在睡觉。'))
        class Unavailable:
            name = 'unavailable'
            def analyze(self, *args):
                raise AppError('synthetic unavailable', 502, 'UNDERSTANDING_FAILED')
        self.app.dialogue.understanding = Unavailable()
        task = self.ask('大家都醒着了。')
        self.assertEqual(task['outcome'], 'UNDERSTANDING_FAILED')
        self.assertIsNone(self.store.confirmed_conditions(self.user['id'], 'conditions', self.scene['id']))

    def test_scope_change_invalidates_previous_plan_before_authorization(self):
        self.confirm(self.ask('室友在睡觉。'))
        old = self.ask('进入阅读状态。')
        self.assert_unknown(self.ask('室友醒了。'))
        result = self.confirm(old)
        self.assertNotEqual(result['status'], 'SUCCESS')
        self.assertEqual(self.upstream.calls, [])

    def test_model_pass_cannot_bypass_review_and_returns_a_usable_question(self):
        class Passing:
            name = 'synthetic-pass'
            def analyze(self, *args):
                return proposal()
        self.app.dialogue.understanding = Passing()
        self.assert_unknown(self.ask('我醒了，帮我准备阅读。'))

    def test_provider_hypothesis_returns_question_without_facts_or_queued_goal(self):
        self.app.dialogue.understanding = ProposedFact('大家都醒着', False)
        result = self.ask('要是大家都醒着，帮我准备阅读。')
        self.assert_unknown(result)
        self.assertNotIn('requested_goal', result)


if __name__ == '__main__':
    unittest.main()
