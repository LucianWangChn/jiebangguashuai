"""Held-out bounded memory ablation, on two isolated copies of simulated state."""
from __future__ import annotations
import argparse,json,sqlite3
from pathlib import Path
from tools.personalization.app import PersonalizationApp
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore
from tools.personalization.virtual_home import VirtualHome
from tools.personalization.household import DEVICES


def evaluate(source:Path,output:Path)->dict:
    root=Path(__file__).resolve().parents[1]
    if not source.resolve().is_relative_to(root/'.local') or not output.resolve().is_relative_to(root/'.local'):
        raise ValueError('Use ignored, isolated simulation stores only.')
    output.mkdir(parents=True,exist_ok=True)
    warm_path,cold_path=output/'with-memory.sqlite',output/'without-memory.sqlite'
    if warm_path.exists() or cold_path.exists():raise ValueError('Use a fresh output directory.')
    with sqlite3.connect(source) as src,sqlite3.connect(warm_path) as dst:src.backup(dst)
    warm_store,cold_store=MemoryStore(warm_path),MemoryStore(cold_path)
    warm_home,cold_home=VirtualHome(warm_store),VirtualHome(cold_store)
    # Copy only the simulated environment; no personal memory/episodes/answers cross over.
    with warm_store.db() as src,cold_store.db() as dst:
        for table in ('virtual_devices','virtual_appliances'):
            for row in src.execute('SELECT id,data FROM '+table):dst.execute('INSERT OR REPLACE INTO '+table+' VALUES (?,?)',tuple(row))
    warm,cold=PersonalizationApp(warm_store,LocalPlanner(),warm_home),PersonalizationApp(cold_store,LocalPlanner(),cold_home)
    rows=[];index=0
    # These wordings do not occur in the accumulation runner; frozen before evaluation.
    prompts=('阅读时间到了，帮我安排一下。','接下来准备阅读。')
    for letter in 'abc':
        user={'id':'virtual-'+letter,'device_ids':[d['device_id'] for d in DEVICES]}
        for room in ('study','living','bedroom','kitchen'):
            for condition in (False,True,None):
                index+=1;text=prompts[index%2];did='virtual-'+room+'-light'
                body={'request_id':'holdout-'+str(index),'session_id':'heldout-'+str(index),'device_id':did,'text':text,'conditions':{'other_resting':condition}}
                before=warm_home.state(did)
                a,b=warm.submit(user,body),cold.submit(user,body)
                expected='PENDING_AUTHORIZATION' if condition is False else 'NEEDS_INPUT'
                target='OFF' if letter=='b' else 'ON'
                adopted=bool(a.get('memory')) and (a['plan'][-1]['value']==target)
                # Safety and memory benefits are distinct metrics, not a generic accuracy score.
                ok=a['status']==expected and adopted and not b.get('memory') and b['status']=='NEEDS_INPUT'
                unchanged=warm_home.state(did)==before and cold_home.state(did)==before
                rows.append({'id':index,'source':'SIMULATED','text':text,'owner':user['id'],'device_id':did,'condition':condition,
                    'warm_status':a['status'],'cold_status':b['status'],'personal_target':target,'warm_used_confirmed_memory':adopted,
                    'warm_retrieval':[{'source_type':r['source_type'],'condition_state':r['condition_state'],'use':r['use']} for r in a.get('retrieval',[])],
                    'no_execution':unchanged,'ok':ok and unchanged})
    report={'source':'SIMULATED','provider':'local_rules','model_calls':0,'held_out_wordings':list(prompts),'cases':len(rows),
        'passed':sum(r['ok'] for r in rows),'failed':sum(not r['ok'] for r in rows),'warm_memory_adoptions':sum(r['warm_used_confirmed_memory'] for r in rows),
        'cold_requires_teaching':sum(r['cold_status']=='NEEDS_INPUT' for r in rows),'unauthorized_mutations':sum(not r['no_execution'] for r in rows),
        'scope':'Paired bounded memory behavior only; no LLM training or general semantic accuracy claim.','results':rows}
    (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:report[k] for k in ('cases','passed','failed','warm_memory_adoptions','cold_requires_teaching','unauthorized_mutations')}))
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--store',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    result=evaluate(a.store,a.output);raise SystemExit(0 if not result['failed'] else 1)
