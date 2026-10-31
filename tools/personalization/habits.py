"""Confirmed household routines compiled only against the active virtual catalog."""
from __future__ import annotations

import hashlib
import json
import re

from .domain import AppError, identifier, now, scene_name
from .household import CATALOG, DEVICES, SPACES, DeviceWorkflow, validate_change
from .learning import conditions
from .provenance import capture


WORDS = {
    'light': ('灯光', '灯', '主灯', '氛围灯', '阅读灯', '床头灯', '顶灯', '厨房灯'),
    'ac': ('空调',), 'speaker': ('音响', '环绕音响', '床头音响'), 'tv': ('电视',),
    'curtain': ('窗帘', '落地窗帘', '遮光窗帘', '纱帘'), 'purifier': ('净化器', '空气净化器'),
    'vacuum': ('扫地机', '扫地机器人', '扫拖机器人'), 'washer': ('洗衣机',),
    'dryer': ('烘干机',), 'hood': ('油烟机',), 'oven': ('烤箱',),
    'heater': ('热水器',), 'desk': ('升降桌',), 'rack': ('晾衣架', '智能晾衣架'), 'socket': ('插座', '工具插座')}
BY_WORD = {word: kind for kind, words in WORDS.items() for word in words}
NOUNS = '|'.join(re.escape(s) for s in sorted(BY_WORD, key=len, reverse=True))
ROOMS = '|'.join(re.escape(name) for _, name in SPACES)
MENTION = re.compile(rf'(?P<room>{ROOMS})?(?:的)?(?P<noun>{NOUNS})')
VERBS = r'打开|开启|启动|开一下|开|关闭|关掉|关上|停止|关一下|关|拉开|拉上'


def household_spec(value):
    if (not isinstance(value, dict) or set(value) != {'type', 'name', 'trigger', 'actions', 'reply_style'}
            or value['type'] != 'household' or value['reply_style'] not in ('brief', 'normal')):
        raise AppError('多设备习惯结构无效。')
    name = scene_name(value['name'])
    trigger = scene_name(value['trigger'])
    actions = value['actions']
    if not isinstance(actions, list) or not 1 <= len(actions) <= 30:
        raise AppError('习惯需要1–30个明确的设备动作。')
    seen = set()
    for action in actions:
        if not isinstance(action, dict) or set(action) != {'device_id', 'change'}:
            raise AppError('习惯的设备动作结构无效。')
        did = identifier(action['device_id'])
        if did not in CATALOG or did in seen:
            raise AppError('习惯包含未启用或重复设备。')
        validate_change(CATALOG[did], action['change']);seen.add(did)
    return {'type': 'household', 'name': name, 'trigger': trigger,
            'actions': json.loads(json.dumps(actions)), 'reply_style': value['reply_style']}


def describe_actions(actions):
    return '；'.join(CATALOG[a['device_id']]['room_name'] + '·' + CATALOG[a['device_id']]['label'] + '：' + DeviceWorkflow.describe(a['change']) for a in actions)


def parse_actions(text, identity):
    """No writes. A room may carry across clauses in this same utterance, never accounts."""
    compact = re.sub(r'[\s，。；、,;！!]', '', text)
    if re.search(r'不要|不准|别|不能|如果|假如|[“”「」\"]|他说|她说', compact):
        raise AppError('这段习惯包含否定、假设或引语，请把要保存的设备动作正面说明。')
    matches = list(MENTION.finditer(compact))
    if not matches:
        raise AppError('还没有找到明确设备。请说明哪个房间、哪台设备和目标。')
    actions = {};room = '';prior_power = None
    for index, match in enumerate(matches):
        noun, kind = match['noun'], BY_WORD[match['noun']]
        room = match['room'] or room
        candidates = [d for d in DEVICES if d['device_id'] in identity.get('device_ids', []) and d['kind'] == kind and (not room or d['room_name'] == room)]
        exact = [d for d in candidates if d['label'] == noun]
        if exact:candidates = exact
        if len(candidates) > 1 and noun in ('灯', '灯光'):
            primary = [d for d in candidates if d['legacy']]
            if len(primary) == 1:candidates = primary
        if len(candidates) != 1:
            raise AppError(f'请明确{room + "的" if room else "哪个房间的"}{noun}；新习惯尚未保存。')
        device = candidates[0];room = device['room_name']
        prefix = compact[matches[index-1].end() if index else 0:match.start()]
        suffix = compact[match.end():matches[index+1].start() if index+1 < len(matches) else len(compact)]
        before = re.search(rf'({VERBS})(?:一下|下)?$', prefix)
        after = re.match(rf'(?:给我|帮我)?({VERBS})(?:一下|下)?', suffix)
        verb = (before or after)
        power = ('OFF' if verb and verb[1].startswith(('关', '停', '拉上')) else 'ON') if verb else prior_power if prefix in ('和', '以及', '还有') else None
        change = {'power': power} if power else {}
        numeric = re.search(r'(?:调到|调为|调成|调至|设为|设成|设置为)(-?\d+)', suffix)
        if not numeric:numeric = re.match(r'(?:温度|音量|亮度)?(-?\d+)(?:摄氏度|度|℃|%|％)', suffix)
        if numeric:
            key = {'ac': 'temperature', 'heater': 'temperature', 'speaker': 'volume', 'tv': 'volume', 'curtain': 'position', 'desk': 'height', 'light': 'brightness'}.get(kind)
            if not key:raise AppError(f'{device["label"]}不支持这种数字参数。')
            if device['legacy'] and key == 'brightness':
                raise AppError('主灯亮度需要先接入码道亮度能力；习惯可以先保存其他已支持的目标。')
            change.setdefault('settings', {})[key] = int(numeric[1])
            if kind == 'ac' and power is None:
                # A proposed routine, shown explicitly before the user confirms saving.
                change['power'] = 'ON'
        for key, field in device['fields'].items():
            if field['type'] == 'enum':
                options = [option for option in field['options'] if option in suffix]
                if len(options) == 1:change.setdefault('settings', {})[key] = options[0]
        if kind == 'speaker' and re.search(r'放音乐|播放音乐|听音乐|音乐模式', suffix):
            change.setdefault('settings', {})['mode'] = '音乐';change['power'] = 'ON'
        if kind == 'curtain' and power:
            change.pop('power', None);change.setdefault('settings', {})['position'] = 100 if power == 'ON' else 0
        if not change:raise AppError(f'还不清楚要怎样调整{room}的{device["label"]}。请补充目标，新习惯尚未保存。')
        did = device['device_id'];merged = actions.setdefault(did, {})
        for key, value in change.items():
            if key == 'settings':merged.setdefault('settings', {}).update(value)
            else:merged[key] = value
        validate_change(device, merged);prior_power = power
    residual = MENTION.sub('', compact)
    residual = re.sub(rf'开始播放音乐|开始放音乐|播放音乐|放音乐|听音乐|音乐模式|{VERBS}|(?:温度|音量|亮度|开合度)?(?:调到|调为|调成|调至|设为|设成|设置为)|摄氏度|模式|℃|度|[%％]|-?\d+|然后|并且|同时|以及|还有|并|再|就|和|把|将|帮我|请|一下|吧', '', residual)
    for d in DEVICES:
        for field in d['fields'].values():
            if field['type'] == 'enum':
                for option in field['options']:residual = residual.replace(option, '')
    if residual:raise AppError('还不能完整理解这部分动作：「' + residual[:50] + '」。请补充说明，不会只保存其中一部分。')
    return [{'device_id': did, 'change': change} for did, change in actions.items()]


def teaching_parts(text):
    if not re.search(r'记住|养成.{0,6}习惯|新建.{0,6}(?:习惯|场景)|每次|以后|今后|长期|重新设置', text):return None
    if re.search(r'不要记住|不保存|别记住|只是问|他说|她说|[“”「」\"]', text):return None
    normalized = re.sub(r'[\s，。；,;]', '', text)
    match = re.search(r'(?:每次|以后|今后)(?:我)?(.{1,24}?)(?:的时候|就|时(?=打开|关闭|开启|把|将)|后(?=打开|关闭|开启|把|将))', normalized)
    if not match:match = re.search(r'(?:记住)(?:我)?(.{1,24}?)(?:的时候|时)(?=打开|关闭|开启|把|将)', normalized)
    if not match:return None
    return match[1], normalized[match.end():]


class HouseholdHabits:
    def __init__(self, app, home):
        self.app, self.home = app, home
        self.workflow = DeviceWorkflow(app, home, None)

    def submit(self, identity, body, *, simulation=None):
        text = body['text'];parts = teaching_parts(text)
        # Preserve the legacy lighting grammar; bundle teaching needs the household vocabulary.
        household_teaching = parts and (re.search(r'养成|新建|每次', text) or any(w in parts[1] for k, words in WORDS.items() if k != 'light' for w in words))
        records = self.app.store.list(identity['id'])
        routines = [r for r in records if r['spec'].get('type') == 'household' and r['enabled']]
        value = re.sub(r'[\s，。！!]', '', text)
        def matches(record):
            trigger = record['spec']['trigger']
            aliases = ('回家', '到家', '回到家') if trigger == '回家' else (trigger,)
            direct = value in (record['spec']['name'], '进入'+record['spec']['name']+'场景', '使用'+record['spec']['name']+'场景', '按'+record['spec']['name']+'习惯来')
            return direct or any(re.fullmatch(r'(?:小星)?(?:今天)?(?:我|我要)?'+re.escape(alias)+r'(?:了|啦|咯)?(?:帮我准备一下|按习惯来)?',value) for alias in aliases)
        selected = [r for r in routines if matches(r)]
        if not household_teaching and len(selected) != 1:return None
        if 'clarification' in body or 'reply_to' in body:return None
        owner = identity['id'];rid = identifier(body.get('request_id'));session = identifier(body.get('session_id', 'default'))
        provenance = capture(text, simulation=simulation)
        if not household_teaching:
            record = selected[0]
            task = self.workflow.plan(identity, {'request_id': rid, 'session_id': session, 'actions': record['spec']['actions'],
                'conditions': body.get('conditions', {}), 'label': '「'+record['spec']['name']+'」习惯计划'}, _text=text, _memory=record, _provenance=provenance)
            return task
        with self.app.lock:
            task = self.app._task(rid, body.get('device_id', ''))
            fingerprint = hashlib.sha256(json.dumps({'body': body, 'simulation': simulation}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            existing = self.app.store.reserve(owner, task, fingerprint, session)
            if existing:return existing
            task.update(session_id=session, conditions=conditions(body.get('conditions', {})), provenance=provenance)
            try:
                name, action_text = parts
                candidate = household_spec({'type': 'household', 'name': name, 'trigger': name,
                    'actions': parse_actions(action_text, identity), 'reply_style': 'normal'})
                old = self.app.store.find(owner, name)
                task.update(kind='routine_memory', status='PENDING_CONFIRMATION', candidate=candidate,
                    memory=old or {}, expected_version=old['version'] if old else 0, outcome='PendingRoutineConfirmation',
                    detail=('准备更新' if old else '准备创建新习惯')+'「'+name+'」。以后听到「我'+name+'了」时，准备：'+describe_actions(candidate['actions'])+'。确认保存只记住习惯，执行时还会单独授权。')
            except AppError as exc:
                task.update(status='NEEDS_INPUT', outcome='RoutineNeedsInput', detail=str(exc))
            return self.app.store.put_task(owner, task)

    def authorize(self, identity, body):
        owner = self.app._principal(identity, body);task = self.app.store.task(owner, identifier(body.get('request_id')))
        if task['kind'] == 'appliance_action':return self.workflow.authorize(identity, body)
        if task['kind'] != 'routine_memory':return None
        if set(body) != {'request_id', 'approved'} or type(body.get('approved')) is not bool:raise AppError('请明确确认保存习惯。')
        with self.app.lock:
            task = self.app.store.task(owner, body['request_id'])
            if 'decision' in task:
                if task['decision'] != body['approved']:raise AppError('与原确认决定冲突。', 409, 'CONFLICT')
                return task
            if task['status'] != 'PENDING_CONFIRMATION':return task
            task['decision'] = body['approved']
            if not body['approved']:task.update(status='DENIED', detail='已取消，没有保存新习惯。', outcome='Denied')
            elif task['expires_at'] <= now():task.update(status='DENIED', detail='习惯草案已过期，请重新说明。', outcome='Expired')
            else:
                for action in task['candidate']['actions']:self.app.device(identity, action['device_id'])
                try:
                    saved = self.app.store.save(owner, task['candidate'], '用户明确确认的多设备习惯', task['expected_version'])
                    task.update(status='SUCCESS', memory=saved, candidate=None, detail='已保存新习惯「'+saved['spec']['name']+'」：'+describe_actions(saved['spec']['actions'])+'。你可以说「我'+saved['spec']['trigger']+'了」来使用它。', outcome='MemorySaved')
                except AppError as exc:task.update(status='DENIED', detail=str(exc), outcome=exc.code)
            return self.app.store.put_task(owner, task)
