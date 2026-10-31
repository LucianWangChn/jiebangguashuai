"""Observable policy comparisons and bounded review choices, never hidden model reasoning."""
from __future__ import annotations

from .domain import AppError
from .learning import condition_state


SOURCE_LABELS = {'rule': '你确认的条件规律', 'agreement': '双方确认的共同约定', 'episode': '一次历史反馈'}
REASON_LABELS = {
    'TARGET_DIFFERS': '目标不同，本次排除',
    'CONDITION_DIFFERS': '当前条件不同，本次排除',
    'MISSING_CONDITION': '当前条件未知，需要先核对',
    'CONFIRMED_MATCH': '当前条件与已确认限制匹配，需要先核对或修正',
    'UNCONFIRMED_REFERENCE': '尚未确认为长期规律，仅供参考',
}


def comparison(item, target, facts):
    state = condition_state(item['conditions'], facts)
    if item['blocked_target'] != target:
        return 'EXCLUDED', 'TARGET_DIFFERS'
    if state == 'EXCLUDED':
        return state, 'CONDITION_DIFFERS'
    if not item['confirmed']:
        return state, 'UNCONFIRMED_REFERENCE'
    return state, 'MISSING_CONDITION' if state == 'UNKNOWN' else 'CONFIRMED_MATCH'


def review_options(inputs, target, facts):
    options = [{'id': 'review_condition', 'label': '先核对当前休息情况'}]
    unknown = any(i['confirmed'] and i['blocked_target'] == target and condition_state(i['conditions'], facts) == 'UNKNOWN' for i in inputs)
    off_blocked = any(i['confirmed'] and i['blocked_target'] == 'OFF' and condition_state(i['conditions'], facts) != 'EXCLUDED' for i in inputs)
    if target == 'ON' and not unknown and not off_blocked:
        options.append({'id': 'once_off', 'label': '仅本次改为关灯'})
    options.append({'id': 'cancel', 'label': '取消这次安排'})
    return options


def explain_uses(task):
    return '；'.join(dict.fromkeys(SOURCE_LABELS.get(r['source_type'], '检索来源') + '：' + REASON_LABELS[r['reason_code']]
        for r in task.get('retrieval', []) if r.get('reason_code') in REASON_LABELS))


def attach_review(task, inputs):
    task['clarification'] = {'kind': 'policy', 'target': None, 'source_task_id': task['request_id'],
        'options': review_options(inputs, task['plan'][-1]['value'], task.get('conditions', {}))}
    task['detail'] = explain_uses({'retrieval': [r for r in task['retrieval'] if r['use'] == 'CLARIFY']}) + '。原候选已冻结，没有执行动作。'
    if any(o['id'] == 'once_off' for o in task['clarification']['options']):
        task['detail'] += '可以选择仅本次关灯，但这会偏离原灯光目标，不保证满足完整需求；长期习惯不变。'


def goal_from_task(task):
    return {'scene_id': task['memory']['id'], 'version': task['expected_version'], 'target': task['plan'][-1]['value']}


def goal_text(record, goal):
    if not isinstance(goal, dict) or set(goal) - {'scene_id', 'version', 'target'} or goal.get('scene_id') != record['id'] or goal.get('version') != record['version']:
        raise AppError('原请求的场景已变化，请重新说明。', 409, 'STALE_MEMORY')
    if 'target' not in goal:
        return f"进入{record['spec']['name']}状态。"
    labels = {'ON': '开灯', 'OFF': '关灯', 'AUTO': '恢复自动'}
    if goal['target'] not in labels:
        raise AppError('原候选目标无效。', 409, 'STALE_MEMORY')
    return f"这次{record['spec']['name']}先{labels[goal['target']]}，不要改我的习惯。"


def resolve_review(app, identity, task, parent, option):
    from .policy import policy_token
    owner = identity['id']
    if parent.get('kind') != 'action' or parent.get('executable') is not False:
        raise AppError('这不是可引用的受阻候选。', 409, 'STALE_POLICY')
    if parent.get('policy_token') != policy_token(app.store.policy_inputs(owner, parent)):
        raise AppError('相关经验或共同约定已变化，请重新评估。', 409, 'STALE_POLICY')
    app.store.check_condition_source(owner, parent)
    record = app.store.get(owner, parent['memory']['id'])
    if option['id'] == 'cancel':
        parent.update(status='DENIED', outcome='CancelledAfterReview', detail='已按你的选择取消本次受阻候选。')
        app.store.put_task(owner, parent)
        task.update(status='SUCCESS', outcome='ConversationCancelled', detail='已取消这次安排，长期习惯与共同约定保持不变。',
            continuation={'state': 'CANCELLED', 'source_task_id': None, 'expires_at': task['expires_at']})
    elif option['id'] == 'review_condition':
        app.store.clear_conditions(owner, task['session_id'])
        app.conversation.clarify(task, 'condition', record, source=parent)
        task['requested_goal'] = goal_from_task(parent)
        task['detail'] = '先核对当前是否有人休息；核对后会按原目标重新检查所有约定。确认条件不代表授权动作。'
    elif option['id'] == 'once_off':
        if 'other_resting' not in task['conditions']:
            task['conditions'] = dict(parent['conditions'])
            task['condition_at'] = parent['condition_at']
            if parent.get('condition_context'):
                task['condition_context'] = parent['condition_context']
        task['trace'].append({'stage': 'correction', 'detail': '你选择了仅本次关灯；重新检索约定并生成独立候选，不改变长期习惯或继承授权。'})
        app.conversation.plan(identity, task, record, 'OFF', False)
    else:
        raise AppError('未知的约束核对选项。')
