"""Owner-bound schedule previews and explicitly authorized virtual time slots."""
import hashlib,json
from .domain import AppError,identifier,now
from .household import DEVICES,CATALOG

class EnergyWorkflow:
    def __init__(self,app,home,development,devices):
        self.app,self.home,self.development,self.devices=app,home,development,devices
        with app.store.db() as db:db.execute('CREATE TABLE IF NOT EXISTS energy_plans (id TEXT PRIMARY KEY,owner TEXT NOT NULL,data TEXT NOT NULL)')
    def template(self,identity):
        candidates=[d for d in DEVICES if d['kind'] in ('washer','dryer','dishwasher','vacuum','charger','heater') and d['device_id'] in identity['device_ids']]
        return {'capacity':3600,'prices':[9,8,3,2,4,8],'quiet_slots':[0,1],
                'devices':[{'id':d['device_id'],'label':d['room_name']+' · '+d['label'],'watts':d['watts'],'duration':2 if d['kind'] in ('washer','dryer') else 1,'earliest':0,'deadline':6,'priority':8 if d['kind']=='heater' else 5,'noisy':d['noisy']} for d in candidates],
                'notice':'每格为一个显式推进的虚拟时段，费用为演示输入；功率来自设备额定值估算。'}
    def get(self,owner,pid):
        with self.app.store.db() as db:row=db.execute('SELECT data FROM energy_plans WHERE id=? AND owner=?',(identifier(pid),owner)).fetchone()
        if not row:raise AppError('调度方案不存在。',404,'NOT_FOUND')
        return json.loads(row[0])
    def save(self,owner,value):
        with self.app.store.db() as db:db.execute('INSERT OR REPLACE INTO energy_plans VALUES (?,?,?)',(value['id'],owner,json.dumps(value,ensure_ascii=False)))
        return value
    def preview(self,identity,body):
        if set(body)!={'request_id','capacity','prices','quiet_slots','devices'}:raise AppError('调度计划字段无效。')
        pid=identifier(body['request_id']);owner=identity['id'];fingerprint=hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest()
        with self.app.lock:
            try:
                old=self.get(owner,pid)
                if old['fingerprint']!=fingerprint:raise AppError('调度标识内容冲突。',409,'CONFLICT')
                return old
            except AppError as exc:
                if exc.code!='NOT_FOUND':raise
            candidates=[];selected=set()
            if not isinstance(body['devices'],list):raise AppError('调度设备列表无效。')
            for item in body['devices']:
                if not isinstance(item,dict) or set(item)!={'id','duration','earliest','deadline','priority'}:raise AppError('调度设备字段无效。')
                did=identifier(item['id']);self.app.device(identity,did);d=CATALOG.get(did)
                if not d or d['protected'] or d['kind'] not in ('washer','dryer','dishwasher','vacuum','charger','heater'):raise AppError('该设备不能参与可移时任务。')
                if did in selected:raise AppError('调度设备重复。')
                selected.add(did);candidates.append({**item,'watts':d['watts'],'noisy':d['noisy']})
            if not isinstance(body['prices'],list):raise AppError('时段费用无效。')
            base=sum(d['watts'] for d in DEVICES if d['device_id'] in identity['device_ids'] and d['device_id'] not in selected and self.home.appliance(d['device_id'])['power']=='ON')
            request={k:body[k] for k in ('capacity','prices','quiet_slots')};request.update(base_load=[base]*len(body['prices']),devices=candidates)
            result=self.development.energy(request)
            plan={'id':pid,'fingerprint':fingerprint,'input':request,**result,'source':'SIMULATED','completed_slot':-1,'pending_request':None,'expires_at':now()+1800,
                  'versions':{d:self.home.appliance(d)['seq'] for d in identity['device_ids'] if d in CATALOG},'notice':'方案仅预览，尚未改变设备；每个虚拟时段需单独授权。'}
            return self.save(owner,plan)
    def slot(self,identity,pid,body):
        if set(body)!={'request_id','session_id','slot'} or type(body['slot']) is not int:raise AppError('虚拟时段请求无效。')
        owner=identity['id']
        with self.app.lock:
            plan=self.get(owner,pid);slot=body['slot']
            if now()>plan['expires_at']:raise AppError('调度方案已过期，请重新规划。')
            if plan['pending_request']:
                task=self.app.store.task(owner,plan['pending_request'])
                if task['status']=='SUCCESS':
                    plan['completed_slot']=task['energy_slot'];plan['pending_request']=None
                    plan['versions']={d:self.home.appliance(d)['seq'] for d in plan['versions']};self.save(owner,plan)
                elif task['status']=='DENIED':plan['pending_request']=None;self.save(owner,plan)
                elif task['request_id']==body['request_id']:return task
                else:raise AppError('上一个时段尚未完成或结果待核实。',409,'PENDING_SLOT')
            if slot!=plan['completed_slot']+1 or not 0<=slot<=len(plan['input']['base_load']):raise AppError('请按顺序推进虚拟时段。')
            active=self.development.active('energy_scheduler')
            if not active or active['source_sha256']!=plan['source_sha256']:raise AppError('调度能力版本变化，请重新规划。')
            if any(self.home.appliance(d)['seq']!=v for d,v in plan['versions'].items()):raise AppError('家庭状态已变化，请重新生成调度方案。',409,'STALE_STATE')
            selected={d['id'] for d in plan['input']['devices']};wanted={e['id'] for e in plan['schedule']['scheduled'] if e['start']<=slot<e['end']}
            actions=[{'device_id':d,'change':{'power':'ON' if d in wanted else 'OFF'}} for d in sorted(selected)]
            if not actions:raise AppError('没有待调度设备。')
            task=self.devices.plan(identity,{'request_id':body['request_id'],'session_id':body['session_id'],'actions':actions,'label':f'虚拟时段 {slot+1} 调度'})
            task.update(energy_plan_id=pid,energy_slot=slot);self.app.store.put_task(owner,task)
            plan['pending_request']=task['request_id'];self.save(owner,plan)
            return task
