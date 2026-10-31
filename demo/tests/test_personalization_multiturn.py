"""Observable multi-turn behavior and authority boundaries; no real devices or cloud."""
import tempfile
import unittest
import json
from pathlib import Path

from demo.tests.test_personalization import FakeProductAgent
from tools.personalization.app import PersonalizationApp
from tools.personalization.domain import AppError
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore
from tools.personalization.dialogue import proposal, validate_proposal
import demo.tests.test_personalization as http_fixture


class MultiTurnTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = MemoryStore(Path(self.temp.name) / 'memory.sqlite')
        self.upstream = FakeProductAgent()
        self.app = PersonalizationApp(self.store, LocalPlanner(), self.upstream)
        self.user = {'id': 'test-owner', 'device_ids': ['test-light']}
        self.counter = 0
        self.scene = self.confirm(self.ask('记住，阅读时保持开灯，结束后恢复自动。'))['memory']

    def tearDown(self):
        self.temp.cleanup()

    def ask(self, text, session='multi', user=None, **extra):
        self.counter += 1
        return self.app.submit(user or self.user, {'request_id': 'multi_' + str(self.counter), 'session_id': session, 'text': text, **extra})

    def confirm(self, task):
        return self.app.authorize(self.user, {'request_id': task['request_id'], 'approved': True})

    def test_pause_resume_scope_and_once_answer_preserve_target(self):
        original = self.ask('阅读改成关灯。')
        paused = self.ask('先暂停一下。')
        self.assertEqual(paused['continuation']['state'], 'PAUSED')
        restored = self.ask('继续刚才的安排。')
        self.assertEqual(restored['clarification'], original['clarification'])
        self.assertLessEqual(restored['expires_at'], original['expires_at'])
        task = self.ask('就这一次。')
        self.assertEqual(task['plan'][-1]['value'], 'OFF')
        self.assertEqual(task['status'], 'PENDING_AUTHORIZATION')
        self.assertEqual(self.upstream.calls, [])

    def test_side_question_does_not_lose_scope_or_authorize(self):
        self.ask('阅读改成关灯。')
        question = self.ask('顺便问一下，你能做什么？')
        self.assertEqual(question['outcome'], 'ConversationReply')
        self.assertEqual(question['continuation']['state'], 'PAUSED')
        self.ask('回到刚才的问题。')
        result = self.ask('以后也这样。')
        self.assertEqual((result['kind'], result['status']), ('memory', 'PENDING_CONFIRMATION'))
        self.assertEqual(self.store.get(self.user['id'], self.scene['id'])['spec']['start'], 'ON')
        self.assertEqual(self.upstream.calls, [])

    def test_pause_revokes_old_grant_and_resume_requires_new_one(self):
        old = self.ask('进入阅读状态。')
        self.ask('等一下，先暂停。')
        self.assertEqual(self.confirm(old)['status'], 'DENIED')
        new = self.ask('继续刚才的安排。')
        self.assertNotEqual(new['request_id'], old['request_id'])
        self.assertEqual(new['status'], 'PENDING_AUTHORIZATION')
        self.assertNotIn('decision', new)
        self.assertEqual(self.upstream.calls, [])

    def test_cancel_then_continue_cannot_resurrect_goal(self):
        self.ask('阅读改成关灯。')
        self.ask('先暂停一下。')
        cancelled = self.ask('算了，不用了。')
        self.assertEqual(cancelled['outcome'], 'ConversationCancelled')
        self.assertEqual(self.ask('继续。')['outcome'], 'NoActiveGoal')
        self.assertEqual(self.upstream.calls, [])

    def test_new_topic_replaces_paused_goal(self):
        self.ask('阅读改成关灯。')
        self.ask('先暂停一下。')
        self.ask('你好。')
        self.assertEqual(self.ask('继续刚才的安排。')['outcome'], 'NoActiveGoal')

    def test_new_target_replaces_paused_target(self):
        self.ask('阅读改成关灯。')
        self.ask('先暂停一下。')
        self.ask('这次阅读先恢复自动，不改习惯。')
        task = self.ask('还是按刚才的来。')
        self.assertEqual(task['plan'][-1]['value'], 'AUTO')
        self.assertEqual(self.upstream.calls, [])

    def test_expired_focus_cannot_be_extended_by_side_questions(self):
        original = self.ask('阅读改成关灯。')
        original['expires_at'] = 1
        self.store.put_task(self.user['id'], original)
        self.ask('先暂停一下。')
        self.assertEqual(self.ask('继续。')['outcome'], 'NoActiveGoal')

    def test_memory_version_changes_block_resume(self):
        self.ask('阅读改成关灯。')
        self.ask('先暂停一下。')
        self.store.toggle(self.user['id'], self.scene['id'], False, self.scene['version'])
        self.assertIn(self.ask('继续。')['outcome'], ('STALE_MEMORY', 'NoActiveGoal'))
        self.assertEqual(self.upstream.calls, [])

    def test_deleted_scene_scrubs_paused_reference(self):
        self.ask('阅读改成关灯。')
        paused = self.ask('先暂停一下。')
        self.store.delete(self.user['id'], self.scene['id'])
        self.assertIsNone(self.store.task(self.user['id'], paused['request_id']).get('continuation'))
        self.assertEqual(self.ask('继续。')['outcome'], 'NoActiveGoal')

    def test_deleted_episode_cannot_be_restored_from_pause(self):
        source = self.ask('进入阅读状态。')
        paused = self.ask('先暂停一下。')
        self.store.delete_episode(self.user['id'], source['request_id'])
        self.assertIsNone(self.store.task(self.user['id'], paused['request_id']).get('continuation'))
        self.assertEqual(self.ask('继续。')['outcome'], 'NoActiveGoal')

    def test_resume_is_owner_and_session_scoped(self):
        self.ask('阅读改成关灯。')
        self.ask('先暂停一下。')
        self.assertEqual(self.ask('继续。', session='different')['outcome'], 'NoActiveGoal')
        self.assertEqual(self.ask('继续。', user={'id': 'other-owner', 'device_ids': ['test-light']})['outcome'], 'NoActiveGoal')

    def test_resume_is_device_scoped(self):
        self.ask('阅读改成关灯。')
        self.ask('先暂停一下。')
        self.user['device_ids'].append('other-light')
        task = self.ask('继续。', device_id='other-light')
        self.assertEqual(task['outcome'], 'STALE_CONTINUATION')

    def test_pause_survives_restart_without_replaying_actions(self):
        self.ask('进入阅读状态。')
        self.ask('先暂停一下。')
        self.app = PersonalizationApp(MemoryStore(self.store.path), LocalPlanner(), self.upstream)
        self.assertEqual(self.ask('继续。')['status'], 'PENDING_AUTHORIZATION')
        self.assertEqual(self.upstream.calls, [])

    def test_success_and_unknown_tasks_cannot_be_resumed(self):
        for outcome in ('SUCCESS', 'UNKNOWN'):
            with self.subTest(outcome=outcome):
                task = self.ask('进入阅读状态。')
                self.upstream.outcome = outcome
                self.confirm(task)
                before = len(self.upstream.calls)
                self.ask('先暂停一下。')
                self.assertEqual(self.ask('继续。')['outcome'], 'NoActiveGoal')
                self.assertEqual(len(self.upstream.calls), before)

    def test_question_only_cannot_be_changed_into_a_device_plan_by_model(self):
        self.ask('进入阅读状态。')
        for text in ('我只是问一下能不能关灯。', '我不是让你开灯，只是问问。', '刚才只是问一下，不是真的要执行。'):
            with self.subTest(text=text):
                result = self.ask(text)
                self.assertEqual(result['outcome'], 'QuestionOnly')
                self.assertEqual(result['plan'], [])
        self.assertEqual(self.upstream.calls, [])

    def test_negated_action_keeps_named_scene_without_inverting_goal(self):
        result = self.ask('我想看书，但别开灯。')
        self.assertEqual(result['outcome'], 'NoDeviceAction')
        self.assertEqual(result['memory']['id'], self.scene['id'])
        self.assertEqual(result['plan'], [])
        self.assertEqual(self.upstream.calls, [])

    def test_contrastive_correction_uses_existing_review_and_new_grant(self):
        old = self.ask('进入阅读状态。')
        review = self.ask('不是开灯，我是说恢复自动。')
        self.assertEqual((review['kind'], review['status']), ('dialogue', 'PENDING_CONFIRMATION'))
        child = self.store.task(self.user['id'], self.confirm(review)['next_task_id'])
        self.assertEqual(child['plan'][-1]['value'], 'AUTO')
        self.assertEqual(child['status'], 'PENDING_AUTHORIZATION')
        self.assertEqual(self.confirm(old)['status'], 'DENIED')
        self.assertEqual(self.upstream.calls, [])

    def test_condition_clarification_retains_explicit_request(self):
        parent = self.ask('室友在睡觉吗，帮我准备阅读。')
        selection = {'request_id': parent['request_id'], 'option_id': 'resting'}
        review = self.ask('当前有人休息', clarification=selection)
        saved = self.confirm(review)
        child = self.store.task(self.user['id'], saved['next_task_id'])
        self.assertEqual(child['status'], 'PENDING_AUTHORIZATION')
        self.assertTrue(child['conditions']['other_resting'])
        self.assertEqual(self.upstream.calls, [])

    def test_explanation_uses_actual_plan_then_resume_rechecks_conditions(self):
        original = self.ask('今天阅读先关灯，不改习惯。')
        answer = self.ask('你为什么这样安排？')
        self.assertEqual(answer['outcome'], 'PlanExplanation')
        self.assertIn('关灯', answer['detail'])
        self.assertIn('临时', answer['detail'])
        task = self.ask('继续刚才的安排。')
        self.assertEqual(task['plan'][-1]['value'], 'OFF')
        self.assertEqual(task['status'], 'PENDING_AUTHORIZATION')
        self.assertLessEqual(task['expires_at'], original['expires_at'])

    def test_http_shaped_client_cannot_inject_focus_or_authority(self):
        with self.assertRaises(AppError):
            self.ask('继续。', continuation={'state': 'PAUSED', 'source_task_id': 'foreign', 'approved': True})

    def test_hypothetical_does_not_become_a_deferred_action_after_fact_confirmation(self):
        question = self.ask('如果室友在休息，准备阅读。')
        self.assertNotIn('requested_goal', question)
        review = self.ask('当前有人休息', clarification={'request_id': question['request_id'], 'option_id': 'resting'})
        result = self.confirm(review)
        self.assertNotIn('next_task_id', result)
        self.assertEqual(self.upstream.calls, [])

    def test_resuming_rechecks_current_explicit_conditions_against_rule(self):
        source = self.ask('进入阅读状态。')
        feedback = self.store.feedback(self.user['id'], {'request_id': source['request_id'], 'verdict': 'reject',
            'reason': '有人休息', 'conditions': {'other_resting': True}, 'propose_rule': True})
        self.store.confirm_rule(self.user['id'], feedback['rule_id'], {'expected_version': 1, 'approved': True})
        old = self.ask('进入阅读状态。', conditions={'other_resting': False})
        self.assertEqual(old['status'], 'PENDING_AUTHORIZATION')
        self.ask('先暂停一下。')
        task = self.ask('继续。', conditions={'other_resting': True})
        self.assertEqual(task['outcome'], 'CONFIRMED_CONSTRAINT')
        self.assertEqual(task['status'], 'NEEDS_INPUT')
        self.assertFalse(task['executable'])
        self.assertEqual(self.upstream.calls, [])

    def test_model_resume_uses_backend_goal_without_inheriting_authority(self):
        self.ask('今天阅读先关灯，不改习惯。')
        self.ask('先暂停一下。')
        class Model:
            name = 'fixture_model'
            def analyze(self, text, context, session):
                self.context = context
                return proposal('resume')
        model = Model()
        self.app.dialogue.understanding = model
        task = self.ask('接着前面那件事聊的目标来。')
        self.assertEqual(model.context['continuation']['target'], 'OFF')
        self.assertNotIn('source_task_id', model.context['continuation'])
        self.assertEqual(task['plan'][-1]['value'], 'OFF')
        self.assertEqual(task['status'], 'PENDING_AUTHORIZATION')
        self.assertNotIn('decision', task)
        self.assertEqual(self.upstream.calls, [])

    def test_model_cannot_restore_a_goal_without_active_source(self):
        class Model:
            name = 'fixture_model'
            def analyze(self, *args):
                return proposal('resume')
        self.app.dialogue.understanding = Model()
        self.assertEqual(self.ask('接着前面的来。')['outcome'], 'NoActiveGoal')

    def test_resume_proposal_rejects_facts_targets_and_negated_intent(self):
        for value in (proposal('resume', target='ON', target_quote='开灯'), proposal('resume', scope='long_term'),
                proposal('resume', facts=[{'key': 'other_resting', 'value': True, 'quote': '有人休息'}])):
            with self.subTest(value=value), self.assertRaises(AppError):
                validate_proposal(value, '继续刚才的安排，有人休息，开灯。')
        with self.assertRaises(AppError):
            validate_proposal(proposal('resume'), '不要继续刚才的安排。')

    def test_question_or_negative_turn_clears_previous_uncertain_state(self):
        self.confirm(self.ask('室友在睡觉。'))
        self.ask('我只是问问室友是不是醒了。')
        self.assertIsNone(self.store.confirmed_conditions(self.user['id'], 'multi', self.scene['id']))

    def test_cancel_word_inside_negation_is_not_cancellation(self):
        self.ask('阅读改成关灯。')
        task = self.ask('不要取消，先告诉我你听懂了什么。')
        self.assertNotEqual(task['outcome'], 'ConversationCancelled')
        self.assertEqual(self.upstream.calls, [])

    def test_continuation_and_requested_goal_match_schema(self):
        from jsonschema import Draft202012Validator
        schema = json.loads((Path(__file__).resolve().parents[2] / 'book/contracts/personalization.schema.json').read_text(encoding='utf-8'))
        self.ask('阅读改成关灯。')
        paused = self.ask('先暂停一下。')
        Draft202012Validator({**schema, '$ref': '#/$defs/continuation'}).validate(paused['continuation'])
        question = self.ask('室友在睡觉吗，帮我准备阅读。')
        Draft202012Validator({**schema, '$ref': '#/$defs/requested_goal'}).validate(question['requested_goal'])
        for operation in ('pause', 'resume', 'cancel', 'question'):
            Draft202012Validator({**schema, '$ref': '#/$defs/dialogue_proposal'}).validate(proposal(operation))

    def test_finish_goal_resume_preserves_auto_instead_of_scene_start_on(self):
        self.ask('进入阅读状态。')
        finish = self.ask('阅读结束。')
        self.assertEqual(finish['plan'][-1]['value'], 'AUTO')
        self.ask('先暂停一下。')
        restored = self.ask('继续。')
        self.assertEqual(restored['plan'][-1]['value'], 'AUTO')
        self.assertEqual(restored['status'], 'PENDING_AUTHORIZATION')
        self.assertEqual(self.upstream.calls, [])

    def test_original_is_clarified_when_habit_and_recent_goal_differ(self):
        self.ask('今天阅读先关灯，不改习惯。')
        question = self.ask('还是按原来的来。')
        self.assertEqual(question['clarification']['kind'], 'target')
        self.assertEqual(question['plan'], [])
        self.assertIn('已保存', question['detail'])
        task = self.ask('开灯。')
        self.assertEqual(task['plan'][-1]['value'], 'ON')
        self.assertEqual(task['status'], 'PENDING_AUTHORIZATION')

    def test_answering_restored_question_does_not_extend_original_deadline(self):
        from tools.personalization.domain import now
        original = self.ask('阅读改成关灯。')
        original['expires_at'] = now() + 30
        self.store.put_task(self.user['id'], original)
        self.ask('先暂停一下。')
        restored = self.ask('继续。')
        self.assertLessEqual(restored['expires_at'], original['expires_at'])
        plan = self.ask('就这一次。')
        self.assertLessEqual(plan['expires_at'], original['expires_at'])
        self.assertEqual(self.upstream.calls, [])


class MultiTurnHttpTests(unittest.TestCase):
    setUp = http_fixture.PersonalizationHttpTests.setUp
    tearDown = http_fixture.PersonalizationHttpTests.tearDown

    def request(self, *args, **kwargs):
        code, _, raw = http_fixture.PersonalizationHttpTests.request(self, *args, **kwargs)
        return code, json.loads(raw.decode('utf-8'))

    def seed(self):
        self.request('/api/v1/requests', 'POST', {'request_id': 'teach', 'session_id': 'http', 'text': '记住，阅读时保持开灯。'})
        self.request('/api/v1/authorizations', 'POST', {'request_id': 'teach', 'approved': True})
        self.request('/api/v1/requests', 'POST', {'request_id': 'old', 'session_id': 'http', 'text': '进入阅读状态。'})
        return self.request('/api/v1/requests', 'POST', {'request_id': 'paused', 'session_id': 'http', 'text': '先暂停一下。'})[1]

    def test_resume_button_is_bound_idempotent_and_never_an_authorization(self):
        paused = self.seed()
        body = {'request_id': 'restored', 'session_id': 'http', 'text': '继续刚才的安排', 'resume_from': paused['request_id']}
        code, task = self.request('/api/v1/requests', 'POST', body)
        self.assertEqual((code, task['outcome']), (200, 'PreviewOnly'))
        self.assertNotIn('decision', task)
        self.assertEqual(self.request('/api/v1/requests', 'POST', body), (code, task))
        _, stale = self.request('/api/v1/requests', 'POST', {**body, 'request_id': 'stale'})
        self.assertEqual(stale['outcome'], 'STALE_CONTINUATION')

    def test_resume_reference_cannot_cross_owner_or_session_or_inject_authority(self):
        paused = self.seed()
        body = {'request_id': 'restore', 'session_id': 'http', 'text': '继续刚才的安排', 'resume_from': paused['request_id']}
        _, foreign = self.request('/api/v1/requests', 'POST', body, token='b' * 40)
        self.assertEqual(foreign['outcome'], 'STALE_CONTINUATION')
        _, other = self.request('/api/v1/requests', 'POST', {**body, 'session_id': 'other'})
        self.assertEqual(other['outcome'], 'STALE_CONTINUATION')
        self.assertEqual(self.request('/api/v1/requests', 'POST', {**body, 'approved': True})[0], 400)


if __name__ == '__main__':
    unittest.main()
