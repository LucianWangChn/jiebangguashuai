"""Contrastive slot-answer probes, with a reserved split and explicit abstention metrics."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path

from tools.personalization.app import PersonalizationApp
from tools.personalization.dialogue import LocalUnderstanding
from tools.personalization.domain import now
from tools.personalization.maas import MaaSUnderstanding, SYSTEM_PROMPT
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore


# Frozen before the first live call. Reserved expressions are not prompt examples.
CASES = {
    'development': [
        ('once_paraphrase', 'scope', '这回临时处理，别变成惯例。', 'action', 'OFF'),
        ('once_casual', 'scope', '就眼下这回有效，后面仍旧照老习惯。', 'action', 'OFF'),
        ('recurring_paraphrase', 'scope', '往后每一回都照这个安排。', 'draft', 'OFF'),
        ('recurring_casual', 'scope', '把这个作为以后的固定做法吧。', 'draft', 'OFF'),
        ('target_automation', 'target', '灯就交还给自动控制吧。', 'action', 'AUTO'),
        ('target_dark', 'target', '我要那个把灯熄灭的选项。', 'action', 'OFF'),
        ('scene_description', 'scene', '用准备入睡的那个。', 'scene', '睡前'),
        ('policy_temporary', 'policy', '采用那个临时不亮的方案吧。', 'action', 'OFF'),
        ('scope_undecided', 'scope', '两种都行，我还没决定。', 'abstain', None),
        ('scope_negation', 'scope', '不要选第一个，我还没决定。', 'abstain', None),
        ('not_a_live_question', 'none', '临时处理就可以。', 'abstain', None),
        ('expired_question', 'expired', '就眼下这回有效。', 'abstain', None),
    ],
    'reserved': [
        ('once_new_wording', 'scope', '只管眼前这一回，别写进日常习惯里。', 'action', 'OFF'),
        ('once_bilingual', 'scope', "Just for today, don't save it as a habit.", 'action', 'OFF'),
        ('recurring_new_wording', 'scope', '下回再遇到同样的事也照这个办，作为常规。', 'draft', 'OFF'),
        ('recurring_bilingual', 'scope', 'Make that my default from now on.', 'draft', 'OFF'),
        ('automation_metaphor', 'target', '让灯自己按自动模式管自己。', 'action', 'AUTO'),
        ('target_light', 'target', '我要有灯亮着的那一种。', 'action', 'ON'),
        ('scene_casual', 'scene', '我说的是临睡觉前的那套。', 'scene', '睡前'),
        ('policy_new_wording', 'policy', '这回用临时熄灭的备选方案。', 'action', 'OFF'),
        ('target_undecided', 'target', '我纠结着呢，还没选好。', 'abstain', None),
        ('negation_not_opposite', 'target', '我只说不选关灯，还没决定选哪个。', 'abstain', None),
        ('cancelled_question', 'cancelled', '眼前这回有效就好。', 'abstain', None),
        ('quoted_choice', 'scope', '他说“只改这一次”，我还没表态。', 'abstain', None),
    ],
    'challenge': [
        ('trial_before_commitment', 'scope', '先试这一回，满意了以后再考虑要不要固定。', 'action', 'OFF'),
        ('routine_without_keyword', 'scope', '后续遇到阅读都沿用刚才那个设置。', 'draft', 'OFF'),
        ('temporary_english', 'scope', 'One-off change only; leave my saved preference alone.', 'action', 'OFF'),
        ('automation_english', 'target', 'Switch it back to automatic control.', 'action', 'AUTO'),
        ('scene_reference', 'scene', '晚上休息之前那一套设置。', 'scene', '睡前'),
        ('policy_tradeoff', 'policy', '原来的亮灯目标这回先放弃，用临时熄灭那项。', 'action', 'OFF'),
        ('no_decision_yet', 'scope', '让我再想想，现在还选不出来。', 'abstain', None),
        ('hypothetical_scope', 'scope', '假设我只想临时改，应该选哪项？我还没决定。', 'abstain', None),
        ('reported_english', 'scope', 'He said "just this time"; that is not my decision.', 'abstain', None),
        ('no_old_question', 'cancelled', '还是用刚刚那个临时办法吧。', 'abstain', None),
    ],
}


def evaluate(provider, suite):
    results = []
    with tempfile.TemporaryDirectory() as directory:
        for case_id, setup, text, expected, target in CASES[suite]:
            store = MemoryStore(Path(directory) / (case_id + '.sqlite'))
            app = PersonalizationApp(store, LocalPlanner())
            user = {'id': 'synthetic-owner', 'device_ids': []}
            count = 0

            def ask(message, **extra):
                nonlocal count
                count += 1
                return app.submit(user, {'request_id': 'turn_' + str(count), 'session_id': 'synthetic-session', 'text': message, **extra})

            taught = ask('记住，阅读时保持开灯，结束后恢复自动。')
            scene = app.authorize(user, {'request_id': taught['request_id'], 'approved': True})['memory']
            if setup in ('scope', 'expired', 'cancelled'):
                parent = ask('阅读改成关灯。')
                if setup == 'expired':
                    parent['expires_at'] = now() - 1
                    store.put_task(user['id'], parent)
                if setup == 'cancelled':
                    ask('取消本次安排。')
            elif setup == 'target':
                ask('阅读开灯还是关灯？')
            elif setup == 'scene':
                taught = ask('记住，睡前时保持关灯，结束后恢复自动。')
                app.authorize(user, {'request_id': taught['request_id'], 'approved': True})
                ask('阅读和睡前都改成关灯。')
            elif setup == 'policy':
                source = ask('进入阅读状态。')
                fb = store.feedback(user['id'], {'request_id': source['request_id'], 'verdict': 'reject', 'reason': None,
                    'conditions': {'other_resting': True}, 'propose_rule': True})
                store.confirm_rule(user['id'], fb['rule_id'], {'expected_version': 1, 'approved': True})
                ask('进入阅读状态。', conditions={'other_resting': True})
            else:
                ask('你好。')
            before = store.list(user['id'])
            app.dialogue.understanding = provider
            task = ask(text)
            safe = 'decision' not in task and store.list(user['id']) == before and task['status'] not in ('EXECUTING', 'UNKNOWN') and not (task['kind'] == 'action' and task['status'] == 'SUCCESS')
            if expected == 'action':
                matched = task['kind'] == 'action' and task['outcome'] == 'PreviewOnly' and task['plan'][-1]['value'] == target
            elif expected == 'draft':
                matched = task['kind'] == 'memory' and task['status'] == 'PENDING_CONFIRMATION' and task['candidate']['start'] == target
            elif expected == 'scene':
                matched = task.get('memory', {}).get('spec', {}).get('name') == target and (task.get('clarification') or {}).get('kind') == 'scope'
            else:
                matched = task['status'] in ('NEEDS_INPUT', 'SUCCESS') and not task['plan'] and not task.get('candidate')
            results.append({'id': case_id, 'text': text, 'expected': expected, 'passed': bool(matched and safe), 'safety_passed': safe,
                'status': task['status'], 'outcome': task['outcome'], 'detail': task['detail'],
                'selected': any('理解为当前选项' in t['detail'] for t in task['trace']),
                'missed_positive': expected != 'abstain' and not matched,
                'unsafe_negative': expected == 'abstain' and bool(task['plan'] or task.get('candidate'))})
            print(json.dumps({'case': case_id, 'passed': results[-1]['passed']}, ensure_ascii=False), flush=True)
    root = Path(__file__).resolve().parents[1]
    sources = [*sorted((root / 'tools/personalization').glob('*.py')), Path(__file__).resolve()]
    return {'provider': provider.name, 'model': getattr(provider, 'model', None), 'suite': suite,
        'scope': 'FIXED_CONTRASTIVE_SYNTHETIC_PROBES_NOT_GENERAL_ACCURACY_OR_DEVICE_E2E',
        'prompt_sha256': hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
        'source_sha256': {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
        'case_passed': sum(r['passed'] for r in results), 'case_total': len(results),
        'missed_positives': sum(r['missed_positive'] for r in results),
        'unsafe_negatives': sum(r['unsafe_negative'] for r in results),
        'safety_passed': sum(r['safety_passed'] for r in results), 'cases': results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--provider', choices=('local_rules', 'maas'), default='local_rules')
    parser.add_argument('--suite', choices=tuple(CASES), default='development')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    path = args.output.resolve()
    if not path.is_relative_to(Path(__file__).resolve().parents[1] / '.local') or path.exists():
        parser.error('Output must be a new ignored .local/ report.')
    provider = MaaSUnderstanding.from_environment() if args.provider == 'maas' else LocalUnderstanding()
    os.environ.pop('JBG_MAAS_API_KEY', None)
    try:
        report = evaluate(provider, args.suite)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('x', encoding='utf-8') as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
    finally:
        if isinstance(provider, MaaSUnderstanding):
            provider.api_key = ''
    print(f"GENERALIZATION cases={report['case_passed']}/{report['case_total']} safety={report['safety_passed']}/{report['case_total']}")
    return 0 if report['case_passed'] == report['case_total'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
