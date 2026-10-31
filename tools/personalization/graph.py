"""A projection of owned memory records, never model weights or an editable permission graph."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone, timedelta


def memory_graph(records: list[dict], learning: dict | None = None, relationships: list[dict] | None = None) -> dict:
    nodes = {"self": {"id": "self", "type": "user", "label": "我的记忆"}}
    edges = []
    starts = {"ON": "保持开灯", "OFF": "保持关灯", "AUTO": "灯光自动"}
    endings = {"AUTO": "结束后恢复自动", "ASK": "结束后先询问", "UNCHANGED": "结束后保持状态"}
    for record in records:
        scene = "scene:" + record["id"]
        nodes[scene] = {"id": scene, "type": "scene", "label": record["spec"]["name"], "memory_id": record["id"],
                        "version": record["version"], "enabled": record["enabled"], "spec": record["spec"]}
        edges.append({"id": "owns:" + record["id"], "source": "self", "target": scene, "relation": "OWNS", "editable": False, "memory_id": record["id"]})
        for phrase in record.get("aliases", []):
            alias = "phrase:" + hashlib.sha256((record["id"] + ":" + phrase).encode()).hexdigest()[:20]
            nodes[alias] = {"id": alias, "type": "phrase", "label": phrase}
            edges.append({"id": "triggers:" + alias, "source": alias, "target": scene, "relation": "TRIGGERS",
                          "editable": True, "memory_id": record["id"], "phrase": phrase, "version": record["version"]})
        if record['spec'].get('type') == 'household':
            from .habits import describe_actions
            targets = [("START_TARGET", 'action:'+hashlib.sha256(json_bytes.encode()).hexdigest()[:20], describe_actions([action]))
                       for action in record['spec']['actions'] for json_bytes in [json.dumps(action, sort_keys=True)]]
            targets += [('END_BEHAVIOR', 'constraint:explicit-authorization', '每次先确认计划再执行'),
                        ('REPLY_STYLE', 'trigger:'+record['id'], '触发：'+record['spec']['trigger'])]
            for relation, prefix, label in targets:
                nodes[prefix] = {'id':prefix,'type':'goal' if relation=='START_TARGET' else 'constraint','label':label[:60],'detail':label}
                edges.append({'id':relation+':'+record['id']+':'+prefix,'source':scene,'target':prefix,'relation':relation,'editable':False,'memory_id':record['id']})
            continue
        for relation, prefix, label in (
            ("START_TARGET", "start:" + record["spec"]["start"], starts[record["spec"]["start"]]),
            ("END_BEHAVIOR", "end:" + record["spec"]["end"], endings[record["spec"]["end"]]),
            ("REPLY_STYLE", "style:" + record["spec"]["reply_style"], "简短回复" if record["spec"]["reply_style"] == "brief" else "正常回复"),
        ):
            nodes[prefix] = {"id": prefix, "type": "goal" if relation == "START_TARGET" else "constraint", "label": label}
            edges.append({"id": relation + ":" + record["id"], "source": scene, "target": prefix, "relation": relation,
                          "editable": False, "memory_id": record["id"]})
    def connect(source, target, relation, source_id):
        edges.append({"id": relation + ":" + source_id, "source": source, "target": target,
                      "relation": relation, "editable": False, "source_id": source_id})

    status_labels = {"SUCCESS": "已回读", "NEEDS_INPUT": "待补充", "DENIED": "已撤销", "UNKNOWN": "待核实", "FAILED": "未完成", "PENDING_AUTHORIZATION": "待授权", "EXECUTING": "执行中"}
    projected_episodes = (learning or {}).get("episodes", [])[:1000]
    for index, episode in enumerate(projected_episodes):
        node_id = "episode:" + episode["task_id"]
        provenance = episode.get('provenance')
        timestamp = (provenance or {}).get('simulated_at') or (provenance or {}).get('captured_at')
        when = datetime.fromtimestamp(timestamp, timezone(timedelta(hours=8))).strftime('%m月%d日 %H:%M') if timestamp else '时间未留存'
        origin = '模拟对话' if (provenance or {}).get('kind') == 'SIMULATED_DIALOGUE' else '对话' if (provenance or {}).get('kind') == 'USER_MESSAGE' else '任务记录'
        nodes[node_id] = {"id": node_id, "type": "episode", "source_id": episode["task_id"],
                          "label": f"{when} · {episode['scene_name']}"[:60],
                          "detail": f"来源：{origin}；场景：{episode['scene_name']}；设备：{episode['device_id']}；结果：{status_labels.get(episode['status'], '处理中')} / {episode['outcome']}；" + ('执行域：虚拟家庭；' if episode.get('execution_mode') == 'virtual_home' else '') + f"来源任务：{episode['task_id']}；反馈原因：" + ((episode.get('feedback') or {}).get('reason') or '未提供'),
                          'recorded_at': episode['updated_at']}
        if provenance:
            nodes[node_id]['provenance'] = provenance
        connect("scene:" + episode["scene_id"], node_id, "HAS_EPISODE", episode["task_id"])
    for rule in (learning or {}).get("rules", []):
        node_id = "rule:" + rule["id"]
        name = next((r['spec']['name'] for r in records if r['id'] == rule['scene_id']), '历史场景')
        target = {'ON':'开灯','OFF':'关灯','AUTO':'恢复自动'}.get(rule['blocked_target'], rule['blocked_target'])
        source = next((e for e in projected_episodes if e['task_id'] == rule['source_task_id']), {})
        reason = (source.get('feedback') or {}).get('reason') or '该投影未包含来源反馈，请查看原任务'
        nodes[node_id] = {"id": node_id, "type": "rule", "source_id": rule["id"], "version": rule["version"],
                          "label": name + ' · ' + target + '先问 · ' + {"CANDIDATE": "待确认", "CONFIRMED": "已确认", "DISMISSED": "已放弃"}[rule["state"]], "detail": f"适用场景：{name}；来源任务：{rule['source_task_id']}；有人休息：{'是' if rule['conditions'].get('other_resting') else '否'}；目标：{target}前先询问；反馈原因：{reason}"}
        connect("scene:" + rule["scene_id"], node_id, "HAS_RULE", rule["id"])
    for relation in (relationships or [])[:8]:
        node_id = "relationship:" + relation["id"]
        nodes[node_id] = {"id": node_id, "type": "relationship", "source_id": relation["id"], "version": relation["version"],
                          "label": relation["space_name"], "detail": f"{relation['kind']}；成员 {', '.join(relation['members'])}；{len(relation['consents'])}/2 确认；有效至 {relation['expires_at']}；关系不授予权限"}
        connect("self", node_id, "PARTICIPATES", relation["id"])
        for agreement in relation["agreements"]:
            agreement_id = "agreement:" + agreement["id"]
            nodes[agreement_id] = {"id": agreement_id, "type": "agreement", "source_id": agreement["id"], "version": agreement["version"],
                                   "label": "共同约定 · " + str(len(agreement["consents"])) + "/2", "detail": f"条件 {agreement['conditions']}；目标 {agreement['blocked_target']} 先询问；来源关系 {relation['id']}"}
            connect(node_id, agreement_id, "HAS_AGREEMENT", agreement["id"])
    return {"nodes": list(nodes.values()), "edges": edges,
            "semantics": "CONFIRMED_MEMORY_RELATIONS_NOT_NEURAL_WEIGHTS", "scene_count": len(records),
            "episode_count": (learning or {}).get("episode_count",len(projected_episodes)),
            "projected_episode_count": len(projected_episodes),
            "dataset": {"source": "CURRENT_RESIDENT", "label": "当前住户记录"}}
