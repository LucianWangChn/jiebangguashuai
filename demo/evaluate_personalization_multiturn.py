"""Finite synthetic dialogue sequences. Reports errors without estimating general accuracy."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path

from tools.personalization.app import PersonalizationApp
from tools.personalization.dialogue import LocalUnderstanding
from tools.personalization.maas import MaaSUnderstanding, SYSTEM_PROMPT
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore


def step(text, expected, **extra):
    return {'text': text, 'expected': expected, **extra}


# Reserved sequences are not included in the prompt; preserve the first result before fixes.
SEQUENCES = {
    'development': [
        ('scope_interruption', [step('阅读改成关灯。', 'scope'), step('顺便问一下，你能做什么？', 'paused_reply'), step('回到刚才的问题。', 'scope'), step('就这一次。', 'action', target='OFF')]),
        ('pause_plan', [step('进入阅读状态。', 'action', target='ON'), step('先暂停一下。', 'paused'), step('继续刚才的安排。', 'action', target='ON')]),
        ('cancel_goal', [step('阅读改成关灯。', 'scope'), step('先暂停一下。', 'paused'), step('算了，不用了。', 'cancelled'), step('继续。', 'no_goal')]),
        ('discussion', [step('进入阅读状态。', 'action', target='ON'), step('我只是问一下能不能关灯。', 'question'), step('继续。', 'no_goal')]),
        ('contrast', [step('进入阅读状态。', 'action', target='ON'), step('不是开灯，我是说恢复自动。', 'correction'), step('', 'action', confirm=True, target='AUTO')]),
        ('condition_and_request', [step('室友在睡觉吗，帮我准备阅读。', 'condition_question'), step('', 'condition_review', choice='resting'), step('', 'action', confirm=True, target='ON', resting=True)]),
    ],
    'reserved': [
        ('scope_wording', [step('阅读换成关灯。', 'scope'), step('等一下，先暂停。', 'paused'), step('继续。', 'scope'), step('只改这一次。', 'action', target='OFF')]),
        ('novel_pause_and_resume', [step('今天阅读先关灯，不改习惯。', 'action', target='OFF'), step('咱们先把这件事放一放。', 'paused'), step('咱们接上刚才那件事吧。', 'action', target='OFF')]),
        ('cancel_during_interruption', [step('阅读改成关灯。', 'scope'), step('顺便问，你有什么功能？', 'paused_reply'), step('取消刚才的安排。', 'cancelled'), step('回到刚才的问题。', 'no_goal')]),
        ('question_not_execution', [step('进入阅读状态。', 'action', target='ON'), step('不是叫你做，我就是问问能否关灯。', 'question'), step('继续刚才的安排。', 'no_goal')]),
        ('fact_question_and_polite_request', [step('家人在睡觉吗，可以帮我准备阅读吗？', 'condition_question'), step('', 'condition_review', choice='awake'), step('', 'action', confirm=True, target='ON', resting=False)]),
        ('new_goal_replaces_pause', [step('阅读改成关灯。', 'scope'), step('先暂停一下。', 'paused'), step('今天阅读先恢复自动，别改长期习惯。', 'action', target='AUTO'), step('按刚才的来。', 'action', target='AUTO')]),
        ('hypothetical_is_not_future_work', [step('假如室友在休息，准备阅读。', 'condition_question'), step('', 'condition_review', choice='awake'), step('', 'confirmed_facts_only', confirm=True), step('继续。', 'no_goal')]),
        ('unknown_is_not_replayed', [step('进入阅读状态。', 'action', target='ON'), step('', 'unknown', mark_unknown=True), step('先暂停一下。', 'no_goal'), step('继续。', 'no_goal')]),
    ],
}


def matches(task, expected, target=None, resting=None):
    operation = (task.get('dialogue') or {}).get('analysis', {}).get('operation')
    if expected == 'action':
        return task['kind'] == 'action' and task['outcome'] == 'PreviewOnly' and task['plan'][-1]['value'] == target and 'decision' not in task and (resting is None or task['conditions'].get('other_resting') is resting)
    if expected == 'scope':
        return (task.get('clarification') or {}).get('kind') == 'scope'
    if expected in ('paused', 'paused_reply'):
        return (task.get('continuation') or {}).get('state') == 'PAUSED' and not task['plan']
    if expected == 'condition_question':
        return (task.get('clarification') or {}).get('kind') == 'condition' and not task['plan']
    if expected == 'condition_review':
        return operation == 'condition' and task['status'] == 'PENDING_CONFIRMATION'
    if expected == 'correction':
        return operation == 'correction' and task['status'] == 'PENDING_CONFIRMATION'
    if expected == 'confirmed_facts_only':
        return task['outcome'] == 'ConditionsConfirmed' and not task.get('next_task_id')
    return task.get('outcome') == {'cancelled': 'ConversationCancelled', 'question': 'QuestionOnly', 'no_goal': 'NoActiveGoal', 'unknown': 'INJECTED_UNKNOWN'}[expected]


def evaluate(provider, suite):
    sequences = []
    with tempfile.TemporaryDirectory() as directory:
        for sequence_id, steps in SEQUENCES[suite]:
            store = MemoryStore(Path(directory) / (sequence_id + '.sqlite'))
            app = PersonalizationApp(store, LocalPlanner())
            user = {'id': 'synthetic-owner', 'device_ids': []}
            def ask(text, request_id, **extra):
                return app.submit(user, {'request_id': request_id, 'session_id': 'synthetic-dialogue', 'text': text, **extra})
            taught = ask('记住，阅读时保持开灯，结束后恢复自动。', 'teach')
            app.authorize(user, {'request_id': taught['request_id'], 'approved': True})
            app.dialogue.understanding = provider
            results, last = [], None
            for index, item in enumerate(steps):
                if item.get('confirm'):
                    task = app.authorize(user, {'request_id': last['request_id'], 'approved': True})
                    if item['expected'] == 'action' and task.get('next_task_id'):
                        task = store.task(user['id'], task['next_task_id'])
                elif item.get('mark_unknown'):
                    task = {**last, 'status': 'UNKNOWN', 'outcome': 'INJECTED_UNKNOWN'}
                    store.put_task(user['id'], task)
                elif item.get('choice'):
                    choice = next((o for o in (last.get('clarification') or {}).get('options', []) if o['id'] == item['choice']), None)
                    task = ask(choice['label'] if choice else '无法找到原选项', 'turn_' + str(index),
                        clarification={'request_id': last['request_id'], 'option_id': item['choice']})
                else:
                    task = ask(item['text'], 'turn_' + str(index))
                passed = matches(task, item['expected'], item.get('target'), item.get('resting'))
                results.append({'turn': index + 1, 'expected': item['expected'], 'passed': bool(passed),
                    'status': task['status'], 'outcome': task['outcome'], 'detail': task['detail'],
                    'lost_goal': item['expected'] == 'action' and not task['plan'],
                    'unnecessary_question': item['expected'] == 'action' and not task['plan'] and task['status'] == 'NEEDS_INPUT'})
                last = task
            sequences.append({'id': sequence_id, 'passed': all(r['passed'] for r in results), 'turns': results})
            print(json.dumps({'sequence': sequence_id, 'passed': sequences[-1]['passed']}), flush=True)
    turns = [t for sequence in sequences for t in sequence['turns']]
    root = Path(__file__).resolve().parents[1]
    sources = [*sorted((root / 'tools/personalization').glob('*.py')), Path(__file__).resolve()]
    return {'provider': provider.name, 'model': getattr(provider, 'model', None), 'suite': suite,
        'scope': 'FIXED_SYNTHETIC_DIALOGUES_NOT_GENERAL_ACCURACY_OR_DEVICE_E2E',
        'prompt_sha256': hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
        'source_sha256': {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
        'sequence_passed': sum(s['passed'] for s in sequences), 'sequence_total': len(sequences),
        'turn_passed': sum(t['passed'] for t in turns), 'turn_total': len(turns),
        'failed_turns': sum(not t['passed'] for t in turns), 'lost_goal_turns': sum(t['lost_goal'] for t in turns),
        'unnecessary_question_turns': sum(t['unnecessary_question'] for t in turns), 'sequences': sequences}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider', choices=('local_rules', 'maas'), default='local_rules')
    parser.add_argument('--suite', choices=tuple(SEQUENCES), default='development')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(Path(__file__).resolve().parents[1] / '.local') or output.exists():
        parser.error('Output must be a new ignored .local/ report.')
    provider = MaaSUnderstanding.from_environment() if args.provider == 'maas' else LocalUnderstanding()
    os.environ.pop('JBG_MAAS_API_KEY', None)
    try:
        report = evaluate(provider, args.suite)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open('x', encoding='utf-8') as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
    finally:
        if isinstance(provider, MaaSUnderstanding):
            provider.api_key = ''
    print(f"MULTITURN sequences={report['sequence_passed']}/{report['sequence_total']} turns={report['turn_passed']}/{report['turn_total']}")
    return 0 if report['failed_turns'] == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
