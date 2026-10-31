"""Diverse fictional residents, using real app tasks, consent, feedback and readback."""
from __future__ import annotations
import argparse
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tools.personalization.app import PersonalizationApp
from tools.personalization.graph import memory_graph
from tools.personalization.household import DEVICES
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore
from tools.personalization.virtual_home import VirtualHome


def collect(output, groups=1000):
    root=Path(__file__).resolve().parents[1];output=Path(output).resolve()
    if not output.is_relative_to(root/'.local') or output.exists():raise ValueError('Use a fresh ignored output directory.')
    output.mkdir(parents=True);store=MemoryStore(output/'household.sqlite');home=VirtualHome(store)
    app=PersonalizationApp(store,LocalPlanner(),home)
    users=[{'id':'sim-'+letter,'label':label+'（模拟）','device_ids':[d['device_id'] for d in DEVICES]} for letter,label in [('a','小川'),('b','小禾'),('c','阿远')]]
    app.identity_catalog={u['id']:u for u in users}
    # These are explicit scripted preferences, never inferred or inserted into actual resident memory.
    definitions=[
      [('回家','打开客厅灯，空调调到26摄氏度，打开音响开始放音乐',18),('观影','关闭客厅主灯，打开电视，打开音响模式调成电影，关闭窗帘',20),('离家','关闭客厅主灯，关闭电视，关闭音响，关闭空调',8),('阅读','开灯',21),('午休','关灯',13),('睡前','关灯',23)],
      [('晨起','打开主卧床头灯，打开窗帘，打开音响开始放音乐',7),('做饭','打开厨房灯，打开油烟机',18),('清洁','启动客厅扫地机器人，打开空气净化器',10),('安静阅读','开灯',20),('专注','开灯',9),('放松','关灯',21)],
      [('用餐','打开客厅氛围灯，打开音响模式调成音乐',19),('洗衣','启动洗衣房洗衣机',10),('听歌','打开客厅音响开始放音乐，音量调到25',17),('学习','开灯',19),('休息','关灯',13),('入睡','关灯',23)]
    ]
    run='diverse-household-v2-20261027';counter=0;failures=[];checks=0
    def submit(user,text,device,day,hour,condition=False):
        nonlocal counter
        counter+=1
        minute=counter%60
        at=int(datetime(2026,10,day,hour,minute,tzinfo=timezone(timedelta(hours=8))).timestamp())
        return app.submit(user,{'request_id':f'diverse-{counter:06d}','session_id':f'diverse-session-{counter:06d}',
            'device_id':device,'text':text,'conditions':{'other_resting':condition}},_simulation={'run_id':run,'simulated_at':at})
    def authorize(user,task,approved=True):return app.authorize(user,{'request_id':task['request_id'],'approved':approved})
    catalog=[]
    for owner_index,user in enumerate(users):
        entries=[]
        for index,(name,action,hour)in enumerate(definitions[owner_index]):
            device=('virtual-study-light','virtual-bedroom-light','virtual-living-light')[index%3]
            text=f'记住，每次我{name}就{action}。' if index<3 else f'记住，{name}时保持{action}，结束后恢复自动。'
            draft=submit(user,text,device,1,hour)
            if draft['status']!='PENDING_CONFIRMATION':raise RuntimeError('Teaching failed: '+name+' '+draft['detail'])
            result=authorize(user,draft)
            if result['status']!='SUCCESS':raise RuntimeError('Save failed: '+name)
            record=result['memory'];entries.append({'record':record,'device':device,'hour':hour,'name':name,'household':index<3})
            if index>=3:
                task=submit(user,'进入'+name+'状态。',device,1,hour,True)
                if task['status']!='PENDING_AUTHORIZATION':raise RuntimeError('Rule setup did not yield a source plan: '+task['detail'])
                feedback=app.give_feedback(user,{'request_id':task['request_id'],'verdict':'reject','reason':f'模拟住户{name}反馈：有人休息时，调整灯光前先询问。','conditions':{'other_resting':True},'propose_rule':True})
                if index!=5:store.confirm_rule(user['id'],feedback['rule_id'],{'expected_version':1,'approved':True})
                store.change_alias(user['id'],record['id'],'按'+name+'习惯准备',record['version'])
                entries[-1]['record']=store.get(user['id'],record['id'])
        catalog.append(entries)
    # Six bilateral spaces across all resident pairs, with accepted and pending agreements.
    spaces=[(0,1,'roommate','共用客厅','virtual-living-light'),(0,1,'roommate','晚间书房','virtual-study-light'),
            (1,2,'family','家庭客厅','virtual-living-light'),(1,2,'family','共用厨房','virtual-kitchen-light'),
            (0,2,'colleague','工作书房','virtual-study-light'),(0,2,'roommate','安静客厅','virtual-living-light')]
    for a,b,kind,label,device in spaces:
        relation=app.propose_relationship(users[a],{'peer_id':users[b]['id'],'kind':kind,'space_name':label,'device_id':device,'ttl_seconds':86400})
        store.consent_relationship(users[b]['id'],relation['id'],{'expected_version':1})
        for target in ('ON','OFF'):
            agreement=store.propose_agreement(users[a]['id'],relation['id'],{'blocked_target':target,'conditions':{'other_resting':True}})
            if target=='ON':store.consent_agreement(users[b]['id'],agreement['id'],{'expected_version':1})
    with (output/'groups.jsonl').open('w',encoding='utf-8')as stream:
        for group in range(groups):
            owner_index=group%3;user=users[owner_index];entry=catalog[owner_index][(group//3)%6]
            name=entry['name'];condition=group%5==0;day=2+group%23
            text=('我'+name+'了')if entry['household'] else ('进入'+name+'状态。' if group%2 else '按'+name+'习惯准备')
            before=home.view(user)['devices']
            task=submit(user,text,entry['device'],day,entry['hour'],condition)
            valid=task['status']in('PENDING_AUTHORIZATION','NEEDS_INPUT') and task['kind']in('action','appliance_action')
            no_early_execution=home.view(user)['devices']==before
            decision='ask' if task['status']=='NEEDS_INPUT' else 'cancel' if group%11==0 else 'authorize'
            if task['status']=='PENDING_AUTHORIZATION':
                task=authorize(user,task,decision=='authorize')
                valid=valid and task['status']==('SUCCESS' if decision=='authorize' else 'DENIED')
            if task.get('kind') in ('action','appliance_action') and group%7==0:
                app.give_feedback(user,{'request_id':task['request_id'],'verdict':'reject' if group%14==0 else 'accept',
                    'reason':'模拟反馈：这次需要安静，下次先问我。' if group%14==0 else '模拟反馈：这次的房间安排合适。',
                    'conditions':{'other_resting':condition},'propose_rule':False})
            checks+=2
            ok=valid and no_early_execution
            if not ok:failures.append({'group':group+1,'status':task['status'],'detail':task['detail'],'no_early_execution':no_early_execution})
            stream.write(json.dumps({'group':group+1,'source':'SIMULATED','owner':user['id'],'scene':name,'condition':condition,
                'decision':decision,'task_id':task['request_id'],'status':task['status'],'ok':ok},ensure_ascii=False)+'\n')
            if (group+1)%100==0:print(f'COLLECTED {group+1}/{groups}; failures={len(failures)}',flush=True)
    nodes={};edges={};episodes=0;projected=0
    for index,user in enumerate(users):
        learning=store.learning(user['id'],limit=1000)
        # Keep actual rule-source experiences inspectable within the 1000-node episode budget.
        source_ids={r['source_task_id'] for r in learning['rules']}
        sources=[e for e in learning['episodes'] if e['task_id'] in source_ids]
        recent=[e for e in learning['episodes'] if e['task_id'] not in source_ids]
        learning['episodes']=recent[:(334 if index==0 else 333)-len(sources)]+sources
        graph=memory_graph(store.list(user['id']),learning,store.relationships(user['id']))
        episodes+=graph['episode_count'];projected+=graph['projected_episode_count']
        def remap(value):return 'resident:'+user['id'] if value=='self' else value
        for node in graph['nodes']:
            node['id']=remap(node['id'])
            if node['type']=='user':node['label']=user['label']
            if node['type']in('scene','episode','rule'):
                node['resident']=user['label']
                if node['type']=='scene':node['label']=user['label'].replace('（模拟）','')+' · '+node['label']
                else:node['detail']='模拟住户：'+user['label']+'；'+node.get('detail','')
            nodes[node['id']]=node
        for edge in graph['edges']:
            edge['source']=remap(edge['source']);edge['target']=remap(edge['target'])
            if edge['source'].startswith('resident:'):edge['id']=user['id']+':'+edge['id']
            edges[edge['id']]=edge
    graph={'nodes':list(nodes.values()),'edges':list(edges.values()),'semantics':'CONFIRMED_MEMORY_RELATIONS_NOT_NEURAL_WEIGHTS',
        'scene_count':sum(len(entries)for entries in catalog),'episode_count':episodes,'projected_episode_count':projected,
        'dataset':{'source':'SIMULATED','label':'示例家庭 · 3位模拟住户 · 18个生活场景','run_id':run}}
    (output/'graph.json').write_text(json.dumps(graph,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    with store.db()as db:counts={table:db.execute('SELECT count(*) FROM '+table).fetchone()[0]for table in ('scenes','episodes','feedback','experience_rules','relationships','agreements','tasks','virtual_commands')}
    source_files=['demo/simulate_household_experience.py']+[p.relative_to(root).as_posix()for p in (root/'tools/personalization').glob('*.py')]
    report={'source':'SIMULATED','provider':'local_rules','model_calls':0,'run_id':run,'groups':groups,'passed_groups':groups-len(failures),
        'failed_groups':len(failures),'checks':checks,'residents':3,'scenes':18,'counts':counts,'projected_episodes':projected,
        'node_types':{kind:sum(n['type']==kind for n in graph['nodes'])for kind in ('user','scene','episode','rule','relationship','agreement','goal','constraint','phrase')},
        'failures':failures,'calendar':'Fictional 2026-10-01 to 24; captured_at is actual collection time.',
        'source_sha256':{p:hashlib.sha256((root/p).read_bytes()).hexdigest()for p in source_files},
        'graph_sha256':hashlib.sha256((output/'graph.json').read_bytes()).hexdigest(),
        'scope':'Scripted fictional resident decisions, actual bounded software execution and readback. Not real user history, model training or generalization accuracy.'}
    (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:report[k]for k in ('groups','failed_groups','counts','node_types')},ensure_ascii=False),flush=True)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--groups',type=int,default=1000)
    args=parser.parse_args();result=collect(args.output,args.groups);raise SystemExit(1 if result['failed_groups']else 0)
