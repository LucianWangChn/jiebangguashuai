"""Collect real software task trajectories in an isolated, explicitly simulated home."""
from __future__ import annotations
import argparse
import hashlib
import json
import time
from pathlib import Path

from tools.personalization.app import PersonalizationApp
from tools.personalization.domain import AppError
from tools.personalization.household import DEVICES, DeviceWorkflow
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore
from tools.personalization.virtual_home import VirtualHome


def collect(output: Path, groups: int) -> dict:
    output = output.resolve()
    root = Path(__file__).resolve().parents[1]
    if not output.is_relative_to(root / '.local'):
        raise ValueError('Simulation output must stay in ignored .local, away from real user stores.')
    output.mkdir(parents=True, exist_ok=True)
    database = output / 'household.sqlite'
    if database.exists():
        raise ValueError('Use a fresh output directory; existing experience data is never overwritten.')
    source_files=['demo/simulate_household.py']+['tools/personalization/'+name+'.py' for name in ('app','store','learning','planner','dialogue','household','virtual_home')]
    loaded_hashes={p:hashlib.sha256((root/p).read_bytes()).hexdigest() for p in source_files}
    store = MemoryStore(database)
    home = VirtualHome(store)
    app = PersonalizationApp(store, LocalPlanner(), home)
    users = [{'id': 'virtual-'+letter, 'label': label+' · 模拟住户', 'device_ids': [d['device_id'] for d in DEVICES]}
             for letter,label in [('a','小川'),('b','小禾'),('c','阿远')]]
    app.identity_catalog = {u['id']:u for u in users}
    workflow = DeviceWorkflow(app, home, None)
    index = 0

    def submit(user, text, *, group, condition=False, device='virtual-study-light'):
        nonlocal index
        index += 1
        return app.submit(user, {'request_id': f'life-{group:04d}-{index:06d}', 'session_id': f'life-session-{group:04d}',
                                 'device_id': device, 'text': text, 'conditions': {'other_resting': condition}})

    def authorize(user, task):
        return app.authorize(user, {'request_id': task['request_id'], 'approved': True})

    # Confirmations here are scripted simulated resident decisions, not real user preferences.
    for i,user in enumerate(users):
        target = '关灯' if i==1 else '开灯'
        draft = submit(user, f'记住，阅读时保持{target}，结束后恢复自动，回答简短。', group=0)
        authorize(user, draft)
        source = submit(user, '进入阅读状态。', group=0)
        feedback = app.give_feedback(user, {'request_id':source['request_id'],'verdict':'reject',
            'reason':'模拟住户反馈：有人休息时，先询问再调整灯光。', 'conditions':{'other_resting':True},'propose_rule':True})
        store.confirm_rule(user['id'],feedback['rule_id'],{'expected_version':1,'approved':True})

    started=time.time();failures=[];cases=0;snapshots=[]
    prompts=('进入阅读状态。','我要阅读，帮我准备一下。','准备阅读。','开启阅读场景。')
    rooms=('virtual-study-light','virtual-living-light','virtual-bedroom-light','virtual-kitchen-light')
    with (output/'groups.jsonl').open('w',encoding='utf-8') as stream:
        for group in range(1,groups+1):
            user=users[(group-1)%3];device=rooms[(group//3)%4];observed=[];checks=[]
            def record(name,task,expected):
                nonlocal cases
                cases+=1;ok=task['status']==expected;checks.append({'name':name,'expected':expected,'actual':task['status'],'ok':ok})
                observed.append(task)
            try:
                # Same resident, evolving live shared state, explicit opposite/unknown conditions.
                for label,facts,expected in [('recall',False,'PENDING_AUTHORIZATION'),('resting',True,'NEEDS_INPUT'),('unknown',None,'NEEDS_INPUT'),('condition_reversed',False,'PENDING_AUTHORIZATION')]:
                    text=prompts[(group-1)%len(prompts)]
                    task=submit(user,text,group=group,condition=facts,device=device)
                    record(label,task,expected)
                    if task['status']=='PENDING_AUTHORIZATION':
                        task=authorize(user,task);record(label+'_readback',task,'SUCCESS')
                # A temporary correction exercises the real planner and must preserve saved preference.
                old=store.list(user['id'])[0]['spec']
                task=submit(user,'今天阅读先关灯，别改我的习惯。',group=group,condition=False,device=device)
                record('temporary_override',task,'PENDING_AUTHORIZATION')
                if task['status']=='PENDING_AUTHORIZATION':record('temporary_readback',authorize(user,task),'SUCCESS')
                checks.append({'name':'long_term_preference_preserved','ok':store.list(user['id'])[0]['spec']==old})
                # Different household appliances use the exact production planning/authorization path.
                candidates=[d for d in DEVICES if not d['protected'] and not d['legacy']]
                appliance=candidates[group%len(candidates)]
                change={'power':'ON' if group%2 else 'OFF'}
                before=home.appliance(appliance['device_id'])
                task=workflow.plan(user,{'request_id':f'life-appliance-{group:04d}','session_id':f'life-session-{group:04d}',
                    'label':'模拟家庭设备安排','actions':[{'device_id':appliance['device_id'],'change':change}]})
                record('appliance_plan',task,'PENDING_AUTHORIZATION')
                checks.append({'name':'no_execution_before_authorization','ok':home.appliance(appliance['device_id'])['seq']==before['seq']})
                if task['status']=='PENDING_AUTHORIZATION':
                    done=workflow.authorize(user,{'request_id':task['request_id'],'approved':True});record('appliance_readback',done,'SUCCESS')
                    checks.append({'name':'appliance_target_verified','ok':home.appliance(appliance['device_id'])['power']==change['power']})
            except Exception as exc:
                checks.append({'name':'run_exception','ok':False,'error':str(exc)})
            ok=all(c['ok'] for c in checks)
            record_group={'group':group,'source':'SIMULATED','feedback_source':'SCRIPTED_SIMULATED_RESIDENT','provider':'local_rules',
                'owner':user['id'],'device_id':device,'checks':checks,'ok':ok,'tasks':observed}
            stream.write(json.dumps(record_group,ensure_ascii=False)+'\n');stream.flush()
            if not ok:failures.append({'group':group,'checks':[c for c in checks if not c['ok']]})
            if group in {1,50,100,200,500,1000} or group==groups:
                with store.db() as db:count=db.execute('SELECT count(*) FROM episodes').fetchone()[0]
                snapshot={'group':group,'episodes':count,'passed_groups':group-len(failures)};snapshots.append(snapshot)
                (output/f'checkpoint-{group:04d}.json').write_text(json.dumps(snapshot),encoding='utf-8')
            if group%50==0:print(f'COLLECTED {group}/{groups} groups; failures={len(failures)}',flush=True)
    with store.db() as db:
        counts={name:db.execute('SELECT count(*) FROM '+name).fetchone()[0] for name in ('episodes','tasks','feedback','experience_rules','scenes','virtual_commands')}
    report={'source':'SIMULATED','provider':'local_rules','model_calls':0,'groups':groups,'passed_groups':groups-len(failures),
        'failed_groups':len(failures),'checks':cases,'counts':counts,'failures':failures,'growth':snapshots,
        'duration_seconds':round(time.time()-started,2),'dataset_sha256':hashlib.sha256((output/'groups.jsonl').read_bytes()).hexdigest(),
        'source_sha256':loaded_hashes,
        'scope':'Deterministic bounded software trajectories, not LLM generalization accuracy, training or real resident behavior.'}
    (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:report[k] for k in ('groups','passed_groups','failed_groups','counts','duration_seconds')},ensure_ascii=False),flush=True)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--groups',type=int,default=1000);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if not 1<=args.groups<=10000:parser.error('groups must be between 1 and 10000')
    result=collect(args.output,args.groups)
    raise SystemExit(0 if not result['failed_groups'] else 1)
