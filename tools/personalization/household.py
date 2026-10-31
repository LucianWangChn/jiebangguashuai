"""Typed, explicitly simulated household catalog; no physical/cloud adapter."""
from __future__ import annotations

from .language import command_text, power_command
from .provenance import capture
import hashlib,json,re
from .domain import AppError,identifier,now
from .policy import policy_token
from .learning import conditions,condition_state

SPACES=(('living','客厅'),('study','书房'),('bedroom','主卧'),('guest','次卧'),('kitchen','厨房'),('bath','卫浴'),('laundry','洗衣房'),('balcony','阳台'),('entry','玄关'),('garage','车库'))
KINDS={
 'light':('照明','◉',12,{'brightness':('number',0,100,50),'color_temperature':('number',2700,6500,4000)}),
 'curtain':('窗帘','▥',35,{'position':('number',0,100,0)}),
 'ac':('空调','❄',1200,{'temperature':('number',16,30,26),'mode':('enum','制冷','制热','除湿','送风'),'fan':('enum','自动','低','中','高')}),
 'tv':('电视','▣',150,{'volume':('number',0,100,25),'input':('enum','影视','电视','投屏','游戏')}),
 'speaker':('音响','♫',40,{'volume':('number',0,100,20),'mode':('enum','音乐','电影','夜间')}),
 'purifier':('净化器','≋',45,{'mode':('enum','自动','睡眠','强力')}),
 'humidifier':('加湿器','♧',30,{'humidity':('number',30,70,50),'mode':('enum','自动','低','高')}),
 'fan':('风扇','✣',45,{'speed':('number',1,5,2),'oscillate':('enum','开启','关闭')}),
 'vacuum':('扫地机','◎',80,{'mode':('enum','待机','清扫','拖地','回充')}),
 'washer':('洗衣机','▣',500,{'program':('enum','标准','轻柔','快洗','强力'),'cycle':('enum','待机','运行','暂停')}),
 'dryer':('烘干机','▤',1800,{'program':('enum','标准','低温','除菌'),'cycle':('enum','待机','运行','暂停')}),
 'dishwasher':('洗碗机','▦',1200,{'program':('enum','节能','标准','强力'),'cycle':('enum','待机','运行','暂停')}),
 'fridge':('冰箱','▯',120,{'temperature':('number',2,8,4)}),
 'freezer':('冷柜','▯',90,{'temperature':('number',-24,-16,-18)}),
 'oven':('烤箱','▣',1800,{'temperature':('number',50,250,180),'timer':('number',0,120,0)}),
 'microwave':('微波炉','▣',1000,{'level':('enum','低','中','高'),'timer':('number',0,30,0)}),
 'hob':('电磁灶','⊙',2100,{'level':('number',1,9,3)}),
 'hood':('油烟机','≋',180,{'speed':('number',1,3,1)}),
 'kettle':('电水壶','♨',1500,{'temperature':('number',40,100,100)}),
 'rice':('电饭煲','♨',700,{'program':('enum','煮饭','煮粥','保温'),'cycle':('enum','待机','运行','暂停')}),
 'coffee':('咖啡机','♨',1100,{'mode':('enum','浓缩','美式','热水')}),
 'water':('净水器','◇',35,{'mode':('enum','常温','温水','热水')}),
 'heater':('热水器','♨',2000,{'temperature':('number',35,65,50),'mode':('enum','节能','标准')}),
 'bathfan':('浴霸','☼',1800,{'mode':('enum','照明','换气','暖风')}),
 'vent':('新风','≋',90,{'speed':('number',1,3,1),'mode':('enum','自动','换气','睡眠')}),
 'dehumidifier':('除湿机','♧',250,{'humidity':('number',35,70,50)}),
 'rack':('晾衣架','╤',45,{'position':('number',0,100,100),'drying':('enum','关闭','开启')}),
 'desk':('升降桌','▤',100,{'height':('number',65,125,75)}),
 'blind':('百叶窗','▥',25,{'position':('number',0,100,0),'angle':('number',0,90,45)}),
 'socket':('插座','⏻',60,{}),
 'charger':('充电桩','ϟ',2200,{'current':('number',6,16,10),'target':('number',20,100,80)}),
 'door':('车库门','▥',300,{'position':('number',0,100,0)}),
 'lock':('门锁','⌑',3,{'locked':('enum','已锁','已解锁')}),
 'camera':('摄像头','◉',8,{'privacy':('enum','隐私遮蔽','安防监看')}),
 'sensor':('环境传感','◇',2,{}),
 'alarm':('烟感报警','△',2,{'armed':('enum','布防','静音')}),
 'leak':('漏水监测','◇',2,{'armed':('enum','布防','静音')}),
 'irrigation':('灌溉','♧',25,{'duration':('number',1,30,5)}),
 'toilet':('智能马桶','▱',50,{'seat_temperature':('number',25,40,32)}),
 'mirror':('镜柜','▯',25,{'brightness':('number',0,100,60),'defog':('enum','关闭','开启')}),
 'towel':('毛巾架','▤',120,{'temperature':('number',35,55,40)})}
# Current, deliberately small demonstration inventory. Historical SQLite rows are retained, not advertised.
ROOM_CATALOG={
 'living':[('light','主灯'),('light','氛围灯'),('curtain','落地窗帘'),('ac','空调'),('tv','电视'),('speaker','环绕音响'),('purifier','空气净化器'),('vacuum','扫拖机器人')],
 'study':[('light','阅读灯'),('ac','空调'),('desk','升降桌')],
 'bedroom':[('light','床头灯'),('curtain','遮光窗帘'),('ac','空调'),('speaker','床头音响')],
 'guest':[('light','顶灯'),('ac','空调')],
 'kitchen':[('light','厨房灯'),('fridge','冰箱'),('hood','油烟机'),('oven','烤箱')],
 'bath':[('heater','热水器')],
 'laundry':[('washer','洗衣机'),('dryer','烘干机')],
 'balcony':[('rack','智能晾衣架'),('curtain','纱帘')],
 'entry':[('lock','门锁'),('camera','门口摄像头'),('alarm','安防报警器')],
 'garage':[('socket','工具插座')]}

DEVICES=[]
for room,name in SPACES:
    seen={}
    for kind,label in ROOM_CATALOG[room]:
        seen[kind]=seen.get(kind,0)+1
        suffix='' if seen[kind]==1 else '-'+str(seen[kind])
        did=f'virtual-{room}-{kind}{suffix}'
        category,icon,watts,fields=KINDS[kind]
        settings={k:v[3] if v[0]=='number' else v[1] for k,v in fields.items()}
        legacy=room in {'living','study','bedroom','kitchen'} and kind=='light' and seen[kind]==1
        DEVICES.append({'device_id':did,'room_id':room,'room_name':name,'label':label,'kind':kind,'category':category,'icon':icon,'watts':watts,
                        'fields':{k:({'type':'number','min':v[1],'max':v[2]} if v[0]=='number' else {'type':'enum','options':list(v[1:])}) for k,v in fields.items()},'defaults':settings,'legacy':legacy,
                        'noisy':kind in {'washer','dryer','vacuum','dishwasher','hood','coffee'},'protected':kind in {'fridge','freezer','sensor','alarm','leak','lock','camera'}})
CATALOG={d['device_id']:d for d in DEVICES}
FIELD_NAMES={'brightness':'亮度','color_temperature':'色温','position':'开合','temperature':'温度','mode':'模式','fan':'风速','volume':'音量','input':'输入','humidity':'湿度','speed':'档位','oscillate':'摇头','program':'程序','cycle':'运行','level':'火力','timer':'定时','drying':'烘干','height':'高度','angle':'角度','current':'电流','target':'目标电量','locked':'锁定','privacy':'隐私','armed':'布防','duration':'时长','seat_temperature':'座温','defog':'除雾'}

def initial(definition):
    return {'device_id':definition['device_id'],'power':'ON' if definition['protected'] else 'OFF','settings':dict(definition['defaults']),'online':True,'seq':0,'source':'SIMULATED'}

def validate_change(definition,change):
    if not isinstance(change,dict) or not change or set(change)-{'power','settings'}:raise AppError('设备变更字段无效。')
    if 'power' in change and change['power'] not in ('ON','OFF'):raise AppError('开关状态无效。')
    if not isinstance(change.get('settings',{}),dict):raise AppError('设备参数无效。')
    for key,value in change.get('settings',{}).items():
        spec=definition['fields'].get(key)
        if not spec:raise AppError('该设备没有此参数。')
        if spec['type']=='number' and (type(value) is not int or not spec['min']<=value<=spec['max']):raise AppError('参数超出设备范围。')
        if spec['type']=='enum' and value not in spec['options']:raise AppError('设备模式无效。')
    return change

class DeviceWorkflow:
    def __init__(self,app,home,development):self.app,self.home,self.development=app,home,development

    def policies(self,owner,actions,scene_id='appliance-control'):
        return [item for action in actions for item in self.app.store.policy_inputs(owner,{'memory':{'id':scene_id},'device_id':action['device_id']})]

    def blocked(self,owner,actions,facts,scene_id='appliance-control'):
        for action in actions:
            target=action['change'].get('power','ON')
            for item in self.app.store.policy_inputs(owner,{'memory':{'id':scene_id},'device_id':action['device_id']}):
                if item['confirmed'] and item['blocked_target']==target and condition_state(item['conditions'],facts)!='EXCLUDED':return True
        return False

    def plan(self,identity,body,*,_text=None,_memory=None,_provenance=None):
        if set(body)-{'request_id','session_id','actions','conditions','label','energy_proof'}:raise AppError('计划字段无效。')
        actions=body.get('actions')
        if not isinstance(actions,list) or not 1<=len(actions)<=96:raise AppError('计划需要1至96个设备动作。')
        seen=set()
        for a in actions:
            if not isinstance(a,dict) or set(a)!={'device_id','change'}:raise AppError('设备动作结构无效。')
            did=identifier(a['device_id']);self.app.device(identity,did)
            if did in seen or did not in CATALOG:raise AppError('设备重复或未登记。')
            seen.add(did);validate_change(CATALOG[did],a['change'])
        owner=identity['id'];rid=identifier(body.get('request_id'));session=identifier(body.get('session_id','default'));facts=conditions(body.get('conditions',{}))
        with self.app.lock:
            task=self.app._task(rid,actions[0]['device_id'])
            fingerprint = body
            if _text is not None or _memory:
                fingerprint = {'body': body, 'text': _text, 'memory_id': (_memory or {}).get('id'),
                               'memory_version': (_memory or {}).get('version')}
            old=self.app.store.reserve(owner,task,hashlib.sha256(json.dumps(fingerprint,sort_keys=True,ensure_ascii=False).encode()).hexdigest(),session)
            if old:return old
            task.update(kind='appliance_action',source='SIMULATED',execution_mode='virtual_home',session_id=session,actions=actions,conditions=facts,
                        state_versions={a['device_id']:self.home.appliance(a['device_id'])['seq'] for a in actions},
                        policy_token=policy_token(self.policies(owner,actions,(_memory or {}).get('id','appliance-control'))),memory=_memory or {},retrieval=[],plan=[{'kind':'appliance','text':CATALOG[a['device_id']]['room_name']+' · '+CATALOG[a['device_id']]['label']+' → '+self.describe(a['change'])} for a in actions])
            if _memory:task['expected_version']=_memory['version']
            task['provenance'] = _provenance or (capture(_text) if _text is not None else {'kind':'DEVICE_PANEL','captured_at':now(),'text':None})
            if self.blocked(owner,actions,facts,(_memory or {}).get('id','appliance-control')):task.update(status='NEEDS_INPUT',outcome='SharedConstraint',detail='已确认经验或共同约定限制当前动作，请先核对条件；整套习惯尚未执行。')
            elif any(not self.home.appliance(a['device_id'])['online'] for a in actions):task.update(status='NEEDS_INPUT',outcome='VIRTUAL_OFFLINE',detail='计划中有离线设备，未执行。')
            else:task.update(status='PENDING_AUTHORIZATION',outcome='PendingAuthorization',detail=body.get('label','家庭设备计划')+'已生成。确认后执行并逐项回读。')
            task['trace'].append({'stage':'planning','detail':f'已核对{len(actions)}台设备的参数、权限、状态版本与共同约定。'})
            return self.app.store.put_task(owner,task)

    @staticmethod
    def describe(change):
        return ' / '.join(([{'ON':'开启','OFF':'关闭'}[change['power']]] if 'power' in change else [])+[FIELD_NAMES.get(k,k)+' '+str(v) for k,v in change.get('settings',{}).items()])

    def authorize(self,identity,body):
        owner=identity['id'];rid=identifier(body.get('request_id'))
        task=self.app.store.task(owner,rid)
        if task.get('kind')!='appliance_action':return None
        if set(body)!={'request_id','approved'} or type(body.get('approved')) is not bool:raise AppError('请明确确认本次计划。')
        with self.app.lock:
            task=self.app.store.task(owner,rid)
            if task['status'] in ('SUCCESS','DENIED','UNKNOWN'):
                if task['status']=='DENIED' and 'authorized' not in task:return task
                if task.get('authorized')!=body['approved']:raise AppError('确认内容冲突。',409,'CONFLICT')
                return task
            if task['status']!='PENDING_AUTHORIZATION':raise AppError('此计划不可执行。',409,'NOT_READY')
            if not body['approved']:task.update(status='DENIED',authorized=False,outcome='Cancelled',detail='已取消，设备状态未变。')
            elif now()>task['expires_at']:task.update(status='NEEDS_INPUT',outcome='Expired',detail='计划已过期，请重新生成。')
            elif any(a['device_id'] not in CATALOG for a in task['actions']):task.update(status='NEEDS_INPUT',outcome='DeviceRetired',detail='计划包含当前未启用的设备，请按现有设备重新规划。')
            elif not self.memory_current(owner,task):task.update(status='NEEDS_INPUT',outcome='StaleMemory',detail='习惯已更新、删除或停用，请重新生成计划。')
            elif task['policy_token']!=policy_token(self.policies(owner,task['actions'],task.get('memory',{}).get('id','appliance-control'))) or self.blocked(owner,task['actions'],task['conditions'],task.get('memory',{}).get('id','appliance-control')):task.update(status='NEEDS_INPUT',outcome='StalePolicy',detail='经验或共同约定已变化，请重新规划。')
            elif any(self.home.appliance(a['device_id'])['seq']!=task['state_versions'][a['device_id']] for a in task['actions']):task.update(status='NEEDS_INPUT',outcome='StaleState',detail='设备状态已变化，请重新规划。')
            else:
                for a in task['actions']:self.app.device(identity,a['device_id'])
                task.update(status='EXECUTING',authorized=True);self.app.store.put_task(owner,task)
                try:
                    result=self.home.apply_batch(rid,owner,task['actions'])
                    task.update(status='SUCCESS',outcome='VerifiedVirtualState',detail=f"{len(result['devices'])}台设备已执行，虚拟状态逐项回读一致。",readback=result)
                    task['trace'].append({'stage':'readback','detail':'持久化事务与动作回执已保存；重复授权不会重放动作。'})
                except Exception:task.update(status='UNKNOWN',outcome='VIRTUAL_UNKNOWN',detail='执行结果待核查，不自动重放。')
            return self.app.store.put_task(owner,task)

    def memory_current(self,owner,task):
        if not task.get('memory'):return True
        try:
            current=self.app.store.get(owner,task['memory']['id'])
            return current['enabled'] and current['version']==task['expected_version']
        except AppError:return False

    def natural(self,identity,body):
        text=body.get('text','')
        compact=command_text(text)
        if compact is None:return None
        scene=re.fullmatch(r'(?:帮我|请|切换到|进入)?(回家模式|离家模式|睡眠模式|影院模式|清洁模式)(?:帮我准备(?:一下)?|帮我安排(?:一下)?|请准备(?:一下)?)?',compact)
        if scene:compact=scene[1]
        if compact in ('回家模式','离家模式','睡眠模式','影院模式','清洁模式'):
            return self.plan(identity,{'request_id':body['request_id'],'session_id':body.get('session_id','default'),'actions':self.preset(identity,compact),'label':compact,'conditions':body.get('conditions',{})},_text=text)
        visible=[d for d in DEVICES if d['device_id'] in identity['device_ids']]
        mentioned=[d for d in visible if (d['room_name']+d['label'] in compact or d['label'] in compact)]
        if not mentioned:mentioned=[d for d in visible if d['category'] in compact]
        room=[name for _,name in SPACES if name in compact]
        if room:mentioned=[d for d in mentioned if d['room_name'] in room]
        if not mentioned:
            selected=CATALOG.get(body.get('device_id'))
            if selected and selected['kind']!='light':mentioned=[selected]
        if len(mentioned)!=1:return None
        d=mentioned[0]
        # Keep legacy scene/brightness parsing unchanged for the four existing lights.
        if d['legacy']:return None
        change={};match=re.search(r'(?:调到|调为|调成|调至|设为|设成|设置为)(-?\d+)',compact)
        if match:
            key=next((k for k in d['fields'] if FIELD_NAMES.get(k,k) in compact),None)
            if key is None:key={'ac':'temperature','heater':'temperature','curtain':'position','blind':'position','speaker':'volume','tv':'volume'}.get(d['kind'])
            if key:change={'settings':{key:int(match[1])}}
        else:
            nouns='|'.join(re.escape(n) for n in {d['label'], d['category'], d['room_name']+d['label'], d['room_name']+d['category']})
            target=power_command(compact.replace('的',''),nouns)
            if target:change={'power':target}
        if d['kind'] in ('curtain','blind','door') and change.get('power'):change={'settings':{'position':100 if change['power']=='ON' else 0}}
        if not change:return None
        return self.plan(identity,{'request_id':body['request_id'],'session_id':body.get('session_id','default'),'actions':[{'device_id':d['device_id'],'change':change}],'conditions':body.get('conditions',{})},_text=text)

    def preset(self,identity,name):
        actions=[]
        for d in DEVICES:
            if d['device_id'] not in identity['device_ids']:continue
            change=None;k=d['kind'];r=d['room_id']
            if name=='离家模式' and not d['protected']:change={'power':'OFF'}
            if name=='回家模式' and r=='living' and k in ('light','ac','purifier'):change={'power':'ON',**({'settings':{'temperature':26}} if k=='ac' else {})}
            if name=='影院模式' and r=='living':
                if k in ('tv','speaker'):change={'power':'ON'}
                if k=='curtain':change={'settings':{'position':0}}
                if k=='light':change={'power':'ON','settings':{'brightness':15}}
            if name=='睡眠模式':
                if k in ('tv','speaker','vacuum','washer','dryer'):change={'power':'OFF'}
                if r=='bedroom' and k=='ac':change={'power':'ON','settings':{'temperature':26,'fan':'低'}}
                if r=='bedroom' and k=='curtain':change={'settings':{'position':0}}
            if name=='清洁模式' and k=='vacuum':change={'power':'ON','settings':{'mode':'清扫'}}
            if change:actions.append({'device_id':d['device_id'],'change':change})
        if not actions:raise AppError('当前范围没有可参与此场景的设备。')
        return actions
