"""Short-lived goal references. Restoring intent always produces unapproved new work."""
from __future__ import annotations

import re

from .dialogue import explicit_target, proposal
from .domain import AppError, identifier, now
from .planner import _name_in
from .reasoning import explain_uses


class TurnFlow:
    def __init__(self, app):
        self.app = app

    def apply_proposal(self, identity, text, operation, task, records, context, source, previous):
        # Only the validated operation is used. References and plans come from the store.
        command = {'pause': '先暂停一下', 'resume': '继续刚才的安排', 'cancel': '取消本次安排', 'question': '我只是问问'}[operation]
        task['understood_operation'] = operation
        return self.intercept(identity, {'text': command}, task, records, context, source, previous)

    def focus(self, identity, task, previous):
        if not previous:
            return None
        pointer = previous.get('continuation') or {}
        linked = pointer.get('state') == 'PAUSED'
        if pointer and not linked:
            return None
        value = self.app.store.task(identity['id'], pointer['source_task_id']) if linked else previous
        if value.get('session_id') != task['session_id'] or value['expires_at'] <= now():
            return None
        if linked and pointer['expires_at'] <= now():
            return None
        allowed_action = value.get('kind') == 'action' and value['status'] in (('NEEDS_INPUT', 'PENDING_AUTHORIZATION', 'DENIED') if linked else ('NEEDS_INPUT', 'PENDING_AUTHORIZATION'))
        allowed_question = bool(value.get('clarification')) and value['status'] == 'NEEDS_INPUT'
        if not (allowed_action or allowed_question):
            return None
        if value['device_id'] != task['device_id']:
            raise AppError('刚才的安排属于不同设备，请重新说明本次目标。', 409, 'STALE_CONTINUATION')
        record = value.get('memory')
        if record:
            current = self.app.store.get(identity['id'], record['id'])
            if not current['enabled'] or current['version'] != value['expected_version']:
                raise AppError('刚才的场景已变化，请重新说明需求。', 409, 'STALE_MEMORY')
        return value

    @staticmethod
    def pause(task, source):
        task['continuation'] = {'state': 'PAUSED' if source else 'CANCELLED',
            'source_task_id': source['request_id'] if source else None,
            'expires_at': min(task['expires_at'], source['expires_at']) if source else task['expires_at']}
        if source:
            task['expires_at'] = task['continuation']['expires_at']
            task['memory'] = source.get('memory', {})
            if source.get('clarification_versions'):
                task['clarification_versions'] = source['clarification_versions']
            if task['memory']:
                task['expected_version'] = source['expected_version']

    def intercept(self, identity, body, task, records, context, source, previous):
        text = body['text'].strip(' \n，。！？,.!?')
        if 'resume_from' in body:
            source_id = identifier(body['resume_from'])
            if 'clarification' in body or not previous or previous['request_id'] != source_id or (previous.get('continuation') or {}).get('state') != 'PAUSED' or text != '继续刚才的安排':
                raise AppError('这张暂停卡片已被替代，请根据当前问题继续。', 409, 'STALE_CONTINUATION')
        # Explicit selections retain their stricter latest-task and label checks.
        if 'clarification' in body:
            return False
        question_only = re.search(r'只是问|只想问|就是问问|不是真的要执行|不是真让你|并不是让你', text)
        if question_only:
            task.update(status='SUCCESS', outcome='QuestionOnly', detail='我理解为只讨论这个问题，不生成或执行设备动作，也不修改长期习惯。需要安排时可以重新说明场景和目标。',
                continuation={'state': 'CANCELLED', 'source_task_id': None, 'expires_at': task['expires_at']})
            return True
        if re.fullmatch(r'(?:我)?(?:今天|最近)?(?:工作|学习|心情)?(?:不太顺|不顺利|很累|好累|有点累|有点烦|不开心|很开心|挺开心|还不错)(?:啊|呀|了)?', text):
            task.update(status='SUCCESS', outcome='ConversationReply', detail='我在听。你可以继续跟我聊，也可以直接告诉我需要怎样调整房间。这句话没有保存成习惯或生成设备动作。')
            return True
        if re.fullmatch(r'(?:算了[，, ]*)?(?:算了|不用了|不需要了|别做了|取消(?:刚才的|这个|本次)?(?:安排|计划|请求)?|算了[，, ]*不用了)', text):
            task.update(status='SUCCESS', outcome='ConversationCancelled', detail='已取消尚未执行的本次安排；长期习惯保持不变。以后需要时请重新说明目标。',
                continuation={'state': 'CANCELLED', 'source_task_id': None, 'expires_at': task['expires_at']})
            return True
        pause = bool(re.fullmatch(r'(?:等一下[，, ]*)?(?:先)?暂停(?:一下)?(?:刚才的安排)?', text))
        resume = bool(re.fullmatch(r'继续(?:刚才的(?:安排|计划|问题))?|回到刚才的(?:安排|问题)|(?:还是|就|照|仍然)?按刚才的来|刚才那个继续', text))
        capabilities = bool(re.fullmatch(r'(?:顺便问(?:一下)?[，, ]*)?(?:你|小星)?(?:能做什么|会做什么|有什么功能|能干什么)', text))
        explain = bool(re.fullmatch(r'(?:你)?为什么(?:这样|这么)(?:安排|计划)|刚才(?:的)?(?:安排|计划)(?:有什么|的)?依据(?:是什么)?|为什么不直接按我的习惯来|为什么要先问我|为什么不能这样安排', text))
        if pause or resume or capabilities or explain:
            focus = self.focus(identity, task, previous)
            if pause:
                self.pause(task, focus)
                task.update(status='NEEDS_INPUT', outcome='ConversationPaused' if focus else 'NoActiveGoal',
                    detail='已暂停这次安排，旧计划不会执行。可以说「继续刚才的安排」，届时会重新检查并生成未授权的新计划。' if focus else '当前没有可暂停的有效安排，请说明场景和目标。')
                return True
            if resume:
                if not focus:
                    task.update(status='NEEDS_INPUT', outcome='NoActiveGoal', detail='当前没有可以继续的有效安排。请说明场景和本次目标；取消、过期或结果未知的任务不会自动重放。')
                    return True
                self.resume(identity, task, focus, records)
                return True
            if focus:
                self.pause(task, focus)
            if capabilities:
                task.update(status='SUCCESS', outcome='ConversationReply', detail='我可以按账号记住场景、准备灯光计划、核对临时条件和处理修正。目前灯光支持开、关与自动控制；保存习惯和执行动作分别确认。' + ('刚才的安排已暂停，可以说「继续刚才的安排」重新核对。' if focus else ''))
            else:
                basis = focus or source
                if basis and basis.get('memory') and basis.get('plan'):
                    label = {'ON': '开灯', 'OFF': '关灯', 'AUTO': '恢复自动'}[basis['plan'][-1]['value']]
                    record = basis['memory']
                    task.update(status='SUCCESS', outcome='PlanExplanation', detail=f"刚才采用你确认的「{record['spec']['name']}」第 {record['version']} 版，候选目标为{label}。" + ('这是本次临时覆盖，长期习惯没有改变。' if basis.get('temporary') else '目标来自已保存的场景。') + ('当前条件或约定限制了计划，原动作不能执行。' if basis.get('executable') is False else '') + '这只是说明依据，没有授权或执行动作。')
                    evidence = explain_uses(basis)
                    if evidence:
                        task['detail'] += '这份候选当时的核对结果：' + evidence + '。'
                else:
                    task.update(status='NEEDS_INPUT', outcome='NoPlanToExplain', detail='当前没有可明确引用的动作计划，请说明要查看哪一次安排。')
            return True
        if re.fullmatch(r'(?:还是|就|照|仍然)?按原来的来|照原来的来', text):
            focus = self.focus(identity, task, previous)
            record = (focus or {}).get('memory') or context
            if record:
                self.app.conversation.clarify(task, 'target', record, source=focus)
                task['detail'] = '「原来的」可能指已保存的习惯，也可能指刚才的临时目标。请明确本次希望采用哪个灯光目标；长期习惯不变。'
            else:
                task.update(status='NEEDS_INPUT', outcome='NoActiveGoal', detail='请说明「原来的」指哪个场景与目标，当前没有可明确承接的安排。')
            return True
        name = _name_in(text, records)
        record = next((r for r in records if r['spec']['name'] == name and r['enabled']), None)
        if re.search(r'(?:不要|别|不许)(?:开灯|关灯|控制灯|执行)|不改变设备', text) and record and not re.search(r'记住|以后|每次|长期|因为|不行|不合适', text):
            task.update(status='NEEDS_INPUT', outcome='NoDeviceAction', memory=record,
                detail=f"我保留你提到的「{record['spec']['name']}」场景，但本次不生成设备动作；否定开灯或关灯不会被解释成相反目标，长期习惯不变。")
            return True
        target = explicit_target(text)
        if source and target and re.search(r'不是(?:开灯|关灯|恢复自动).*(?:而是|是|我是说)', text) and not re.search(r'如果|假如|要是|可能|[“”「」\"]', text):
            scope = 'long_term' if re.search(r'以后|今后|每次|长期|记住', text) else 'once'
            return self.app.dialogue.intercept(identity, text, task, records, context, source, None,
                _understood=proposal('correction', target=target[0], target_quote=target[1], scope=scope))
        return False

    def resume(self, identity, task, source, records):
        task['resumed_task_id'] = source['request_id']
        task['expires_at'] = min(task['expires_at'], source['expires_at'])
        if source.get('clarification'):
            for key in ('memory', 'expected_version', 'clarification', 'clarification_versions', 'requested_goal'):
                if key in source:
                    task[key] = source[key]
            task.update(status='NEEDS_INPUT', outcome='DialogueNeedsInput', detail=source['detail'])
        else:
            record = self.app.store.get(identity['id'], source['memory']['id'])
            self.app.conversation.plan(identity, task, record, source['plan'][-1]['value'], False,
                default=not source.get('temporary', False) and source['plan'][-1]['value'] == record['spec']['start'])
        task['trace'].append({'stage': 'understanding', 'detail': '已从本会话有效目标恢复需求；旧授权不继承，条件和策略重新核对，原有效期不延长。'})
