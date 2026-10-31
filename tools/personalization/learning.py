"""Product experiences and bilateral constraints. Never engineering memory or authority."""
from __future__ import annotations

import hashlib
import json
import uuid

from .domain import AppError, identifier, now, scene_name


def conditions(value) -> dict:
    if not isinstance(value, dict) or set(value) - {"other_resting"}:
        raise AppError("当前只支持明确填写的「有人休息」条件。")
    if any(v is not None and type(v) is not bool for v in value.values()):
        raise AppError("条件只能为是、否或未知。")
    return dict(value)


def condition_state(expected: dict, current: dict) -> str:
    if any(k in current and current[k] is not None and current[k] != v for k, v in expected.items()):
        return "EXCLUDED"
    if any(current.get(k) is None for k in expected):
        return "UNKNOWN"
    return "MATCH"


def episode_target(episode):
    if episode.get('actions'):
        return episode['actions'][0]['change'].get('power','ON')
    return episode['plan'][-1]['value']


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS episodes (
            owner TEXT NOT NULL, task_id TEXT NOT NULL, scene_id TEXT NOT NULL, data TEXT NOT NULL,
            PRIMARY KEY(owner,task_id));
        CREATE TABLE IF NOT EXISTS feedback (
            owner TEXT NOT NULL, task_id TEXT NOT NULL, data TEXT NOT NULL,
            PRIMARY KEY(owner,task_id));
        CREATE TABLE IF NOT EXISTS erased_episodes (
            owner TEXT NOT NULL, task_id TEXT NOT NULL, PRIMARY KEY(owner,task_id));
        CREATE TABLE IF NOT EXISTS experience_rules (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, scene_id TEXT NOT NULL, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS relationships (
            id TEXT PRIMARY KEY, first_user TEXT NOT NULL, second_user TEXT NOT NULL, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS agreements (
            id TEXT PRIMARY KEY, relationship_id TEXT NOT NULL, data TEXT NOT NULL);
    """)


def record_task(db, owner, task, previous):
    """Called in the same transaction as task persistence; no fabricated historical events."""
    events = list(previous.get("events", []))
    old_trace = previous.get("trace", []) if events else []
    additions = task.get("trace", [])[len(old_trace):]
    for item in additions:
        seq = len(events) + 1
        events.append({"event_id": hashlib.sha256(f"{owner}:{task['request_id']}:{seq}".encode()).hexdigest()[:32],
                       "sequence": seq, "at": now(), "stage": item["stage"], "status": task["status"], "summary": item["detail"]})
    if not events or previous.get("status") != task["status"] or previous.get("outcome") != task.get("outcome"):
        seq = len(events) + 1
        events.append({"event_id": hashlib.sha256(f"{owner}:{task['request_id']}:{seq}".encode()).hexdigest()[:32],
                       "sequence": seq, "at": now(), "stage": "task", "status": task["status"], "summary": task["detail"]})
    task["events"] = events
    memory = task.get("memory", {})
    if task.get("kind") not in ('action', 'appliance_action') or not memory:
        return
    if db.execute("SELECT 1 FROM erased_episodes WHERE owner=? AND task_id=?", (owner, task["request_id"])).fetchone():
        return
    episode = {"task_id": task["request_id"], "session_id": task.get("session_id", ""), "scene_id": memory["id"],
               "scene_name": memory["spec"]["name"], "scene_version": task["expected_version"],
               "conditions": task.get("conditions", {}), "condition_source": "USER_CONFIRMED_DIALOGUE" if task.get("condition_context") else "USER_EXPLICIT_REQUEST",
               "condition_source_task_id": (task.get("condition_context") or {}).get("source_task_id"),
               "condition_at": task.get("condition_at"), "device_id": task["device_id"],
               "plan": task["plan"], "status": task["status"], "outcome": task.get("outcome"),
               "authorization": task.get("decision"), "snapshot": task.get("snapshot"),
               "execution_mode": task["execution_mode"], "tool_results": task.get("tool_results", []), "updated_at": now()}
    if task.get('provenance'):
        episode['provenance'] = task['provenance']
    if task.get('actions'):
        episode['actions'] = task['actions']
        episode['authorization'] = task.get('authorized')
        episode['snapshot'] = task.get('readback')
    db.execute("INSERT INTO episodes VALUES (?,?,?,?) ON CONFLICT(owner,task_id) DO UPDATE SET data=excluded.data",
               (owner, task["request_id"], memory["id"], json.dumps(episode, ensure_ascii=False)))


class LearningStore:
    def learning(self, owner: str, *, limit: int = 100) -> dict:
        limit = max(1, min(1000, int(limit)))
        with self.db() as db:
            total = db.execute("SELECT count(*) FROM episodes WHERE owner=?", (owner,)).fetchone()[0]
            episodes = [json.loads(r[0]) for r in db.execute("SELECT data FROM episodes WHERE owner=? ORDER BY rowid DESC LIMIT ?", (owner,limit))]
            feedback = {r[0]: json.loads(r[1]) for r in db.execute("SELECT f.task_id,f.data FROM feedback f JOIN (SELECT task_id FROM episodes WHERE owner=? ORDER BY rowid DESC LIMIT ?) e ON e.task_id=f.task_id WHERE f.owner=?", (owner,limit,owner))}
            rules = [json.loads(r[0]) for r in db.execute("SELECT data FROM experience_rules WHERE owner=? ORDER BY rowid DESC", (owner,))]
        return {"episodes": [{**e, "feedback": feedback.get(e["task_id"])} for e in episodes], "rules": rules,
                "episode_count": total, "returned_episode_count": len(episodes)}

    def feedback(self, owner: str, body: dict) -> dict:
        if not isinstance(body, dict) or set(body) != {"request_id", "verdict", "reason", "conditions", "propose_rule"}:
            raise AppError("反馈字段无效。")
        task_id = identifier(body["request_id"])
        if body["verdict"] not in ("accept", "reject", "correct") or type(body["propose_rule"]) is not bool:
            raise AppError("反馈决定无效。")
        reason = body["reason"]
        if reason is not None and (not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 400):
            raise AppError("原因可留空，或填写 1–400 字。")
        facts = conditions(body["conditions"])
        if body["propose_rule"] and (body["verdict"] == "accept" or not facts or any(v is None for v in facts.values())):
            raise AppError("候选规律需要拒绝/纠正和明确条件；不会猜测原因。")
        with self.db() as db:
            row = db.execute("SELECT data,scene_id FROM episodes WHERE owner=? AND task_id=?", (owner, task_id)).fetchone()
            if row is None:
                raise AppError("经历不存在。", 404, "NOT_FOUND")
            old = db.execute("SELECT data FROM feedback WHERE owner=? AND task_id=?", (owner, task_id)).fetchone()
            if old:
                saved = json.loads(old[0])
                if saved["input"] != body:
                    raise AppError("此经历已有不同反馈，请删除该经历后重新记录。", 409, "FEEDBACK_CONFLICT")
                return saved
            episode = json.loads(row["data"])
            task = json.loads(db.execute("SELECT data FROM tasks WHERE owner=? AND id=?", (owner, task_id)).fetchone()[0])
            if task["status"] == "EXECUTING":
                raise AppError("执行中请先查询原任务。", 409, "TASK_EXECUTING")
            saved = {"input": body, "reason": reason.strip() if reason else None, "reason_status": "USER_STATED" if reason else "UNKNOWN",
                     "conditions": facts, "at": now(), "rule_id": None}
            if body["propose_rule"]:
                rule_id = "rule_" + uuid.uuid4().hex
                rule = {"id": rule_id, "scene_id": row["scene_id"], "source_task_id": task_id,
                        "conditions": facts, "blocked_target": episode_target(episode), "state": "CANDIDATE", "version": 1,
                        "effect": "ASK_BEFORE_ACTION", "created_at": now()}
                db.execute("INSERT INTO experience_rules VALUES (?,?,?,?)", (rule_id, owner, row["scene_id"], json.dumps(rule)))
                saved["rule_id"] = rule_id
            db.execute("INSERT INTO feedback VALUES (?,?,?)", (owner, task_id, json.dumps(saved, ensure_ascii=False)))
            if body["verdict"] != "accept" and task["status"] in ("PENDING_AUTHORIZATION", "NEEDS_INPUT"):
                task.update(status="DENIED", outcome="FeedbackRejected", detail="已根据你的反馈撤销旧计划；修正需生成新计划并重新授权。")
                task["trace"].append({"stage": "feedback", "detail": "收到明确拒绝或纠正；未推测原因，未执行修正动作。"})
                self._put_task(db, owner, task)
            return saved

    def confirm_rule(self, owner: str, rule_id: str, body: dict, *, exclude_task: str | None = None) -> dict:
        if not isinstance(body, dict) or set(body) != {"expected_version", "approved"} or type(body["approved"]) is not bool or type(body["expected_version"]) is not int:
            raise AppError("规律确认参数无效。")
        with self.db() as db:
            row = db.execute("SELECT data FROM experience_rules WHERE owner=? AND id=?", (owner, rule_id)).fetchone()
            if row is None:
                raise AppError("规律不存在。", 404, "NOT_FOUND")
            rule = json.loads(row[0])
            if rule["version"] != body["expected_version"] or rule["state"] != "CANDIDATE":
                raise AppError("规律已变化，请刷新。", 409, "STALE_RULE")
            rule.update(state="CONFIRMED" if body["approved"] else "DISMISSED", version=rule["version"] + 1)
            db.execute("UPDATE experience_rules SET data=? WHERE owner=? AND id=?", (json.dumps(rule), owner, rule_id))
            self._invalidate(db, [owner], "经验规律已更新，请重新生成计划。", exclude_task=exclude_task)
            return rule

    def delete_episode(self, owner: str, task_id: str):
        with self.db() as db:
            if not db.execute("DELETE FROM episodes WHERE owner=? AND task_id=?", (owner, task_id)).rowcount:
                raise AppError("经历不存在。", 404, "NOT_FOUND")
            db.execute("INSERT OR IGNORE INTO erased_episodes VALUES (?,?)", (owner, task_id))
            rule_ids = [r[0] for r in db.execute("SELECT id FROM experience_rules WHERE owner=? AND json_extract(data,'$.source_task_id')=?", (owner, task_id))]
            db.execute("DELETE FROM feedback WHERE owner=? AND task_id=?", (owner, task_id))
            for rule_id in rule_ids:
                db.execute("DELETE FROM experience_rules WHERE owner=? AND id=?", (owner, rule_id))
            # Derived retrieval copies and public event summaries must not resurrect erased reasons.
            for row in db.execute("SELECT data FROM tasks WHERE owner=?", (owner,)).fetchall():
                task = json.loads(row[0])
                if task["request_id"] == task_id or (task.get("dialogue") or {}).get("source_task_id") == task_id or (task.get("clarification") or {}).get("source_task_id") == task_id or (task.get("continuation") or {}).get("source_task_id") == task_id or any(r.get("source_id") in [task_id, *rule_ids] for r in task.get("retrieval", [])):
                    db.execute("DELETE FROM dialogue_conditions WHERE owner=? AND json_extract(data,'$.source_task_id')=?", (owner, task["request_id"]))
                    task.update(retrieval=[], trace=[], events=[], corrections=[], dialogue=None, clarification=None, continuation=None, requested_goal=None)
                    task.pop('provenance', None)
                    if task["status"] == "PENDING_CONFIRMATION" and task["kind"] == "dialogue":
                        task.update(status="DENIED", outcome="SourceDeleted", detail="关联经历已删除，不能再确认派生理解。")
                    db.execute("UPDATE tasks SET data=? WHERE owner=? AND id=?", (json.dumps(task), owner, task["request_id"]))
            self._invalidate(db, [owner], "相关经历已删除，请重新生成计划。")

    def relationships(self, owner: str) -> list[dict]:
        with self.db() as db:
            result = []
            for row in db.execute("SELECT * FROM relationships WHERE first_user=? OR second_user=? ORDER BY rowid DESC", (owner, owner)):
                relation = json.loads(row["data"])
                relation["agreements"] = [json.loads(r[0]) for r in db.execute("SELECT data FROM agreements WHERE relationship_id=?", (row["id"],))]
                result.append(relation)
            return result

    @staticmethod
    def _relationship(db, owner, relation_id):
        row = db.execute("SELECT data FROM relationships WHERE id=? AND (first_user=? OR second_user=?)", (relation_id, owner, owner)).fetchone()
        if row is None:
            raise AppError("关系不存在。", 404, "NOT_FOUND")
        return json.loads(row[0])

    def propose_relationship(self, owner: str, body: dict) -> dict:
        if not isinstance(body, dict) or set(body) != {"peer_id", "kind", "space_name", "device_id", "ttl_seconds"}:
            raise AppError("关系字段无效。")
        peer = identifier(body["peer_id"])
        if peer == owner or body["kind"] not in ("roommate", "family", "colleague"):
            raise AppError("需要明确的另一位成员和支持的关系类型。")
        if type(body["ttl_seconds"]) is not int or not 60 <= body["ttl_seconds"] <= 86400 * 30:
            raise AppError("关系有效期须为 60 秒到 30 天。")
        value = {"id": "rel_" + uuid.uuid4().hex, "members": [owner, peer], "kind": body["kind"],
                 "space_name": scene_name(body["space_name"]), "device_id": body["device_id"],
                 "consents": [owner], "source": "EXPLICIT_MEMBER_STATEMENT", "version": 1, "expires_at": now() + body["ttl_seconds"]}
        with self.db() as db:
            db.execute("INSERT INTO relationships VALUES (?,?,?,?)", (value["id"], owner, peer, json.dumps(value, ensure_ascii=False)))
        return value

    def consent_relationship(self, owner: str, relation_id: str, body: dict) -> dict:
        if not isinstance(body, dict) or set(body) != {"expected_version"} or type(body["expected_version"]) is not int:
            raise AppError("关系确认字段无效。")
        with self.db() as db:
            value = self._relationship(db, owner, relation_id)
            if value["version"] != body["expected_version"] or value["expires_at"] <= now():
                raise AppError("关系已变化或过期。", 409, "STALE_RELATIONSHIP")
            if owner not in value["consents"]:
                value["consents"].append(owner)
                value["version"] += 1
                db.execute("UPDATE relationships SET data=? WHERE id=?", (json.dumps(value, ensure_ascii=False), relation_id))
                self._invalidate(db, value["members"], "共同空间关系已更新，请重新生成计划。")
            return value

    def propose_agreement(self, owner: str, relation_id: str, body: dict) -> dict:
        if not isinstance(body, dict) or set(body) != {"blocked_target", "conditions"} or body["blocked_target"] not in ("ON", "OFF", "AUTO"):
            raise AppError("约定字段无效。")
        facts = conditions(body["conditions"])
        if not facts or any(v is None for v in facts.values()):
            raise AppError("约定必须具有明确适用条件。")
        with self.db() as db:
            relation = self._relationship(db, owner, relation_id)
            if len(relation["consents"]) != 2 or relation["expires_at"] <= now():
                raise AppError("需双方先确认有效关系。", 409, "RELATIONSHIP_UNCONFIRMED")
            value = {"id": "agreement_" + uuid.uuid4().hex, "relationship_id": relation_id, "blocked_target": body["blocked_target"],
                     "conditions": facts, "consents": [owner], "version": 1, "effect": "ASK_BEFORE_ACTION"}
            db.execute("INSERT INTO agreements VALUES (?,?,?)", (value["id"], relation_id, json.dumps(value)))
            return value

    def consent_agreement(self, owner: str, agreement_id: str, body: dict) -> dict:
        if not isinstance(body, dict) or set(body) != {"expected_version"} or type(body["expected_version"]) is not int:
            raise AppError("约定确认字段无效。")
        with self.db() as db:
            row = db.execute("SELECT * FROM agreements WHERE id=?", (agreement_id,)).fetchone()
            if row is None:
                raise AppError("约定不存在。", 404, "NOT_FOUND")
            relation = self._relationship(db, owner, row["relationship_id"])
            value = json.loads(row["data"])
            if relation["expires_at"] <= now() or value["version"] != body["expected_version"]:
                raise AppError("约定已变化或关系过期。", 409, "STALE_AGREEMENT")
            if owner not in value["consents"]:
                value["consents"].append(owner)
                value["version"] += 1
                db.execute("UPDATE agreements SET data=? WHERE id=?", (json.dumps(value), agreement_id))
                self._invalidate(db, relation["members"], "共同空间约定已更新，请重新生成计划。")
            return value

    def delete_relationship(self, owner: str, relation_id: str):
        with self.db() as db:
            relation = self._relationship(db, owner, relation_id)
            db.execute("DELETE FROM agreements WHERE relationship_id=?", (relation_id,))
            db.execute("DELETE FROM relationships WHERE id=?", (relation_id,))
            self._invalidate(db, relation["members"], "共同空间关系已撤销，请重新生成计划。")
            tasks = [(row['owner'], json.loads(row['data'])) for row in db.execute("SELECT owner,data FROM tasks WHERE owner IN (?,?)", relation['members']).fetchall()]
            affected = {(who, task['request_id']) for who, task in tasks if any(r.get('relationship_id') == relation_id for r in task.get('retrieval', []))}
            while True:
                previous_size = len(affected)
                for who, task in tasks:
                    refs = [(task.get(key) or {}).get('source_task_id') for key in ('clarification', 'dialogue', 'continuation')]
                    if any((who, ref) in affected for ref in refs):
                        affected.add((who, task['request_id']))
                if len(affected) == previous_size:
                    break
            for who, task in tasks:
                if (who, task['request_id']) in affected:
                    task.update(retrieval=[], trace=[], events=[], corrections=[], clarification=None, continuation=None, requested_goal=None)
                    if task['status'] == 'NEEDS_INPUT':
                        task.update(outcome='SourceWithdrawn', detail='相关共同约定已撤销，请重新评估本次需求。')
                    db.execute('UPDATE tasks SET data=? WHERE owner=? AND id=?', (json.dumps(task), who, task['request_id']))

    def policy_inputs(self, owner: str, task: dict) -> list[dict]:
        scene_id = task["memory"]["id"]
        learning = self.learning(owner)
        result = [{"source_id": r["id"], "source_type": "rule", "version": r["version"], "conditions": r["conditions"],
                   "blocked_target": r["blocked_target"], "confirmed": r["state"] == "CONFIRMED"}
                  for r in learning["rules"] if r["scene_id"] == scene_id and r["state"] != "DISMISSED"]
        # Presentation pagination is not a policy change. Select feedback-bearing
        # sources directly, so recording this pending task cannot evict its basis.
        with self.db() as db:
            sources = db.execute("SELECT e.data,f.data FROM episodes e JOIN feedback f ON e.owner=f.owner AND e.task_id=f.task_id WHERE e.owner=? AND e.scene_id=? ORDER BY e.rowid DESC LIMIT 100", (owner,scene_id)).fetchall()
        for row in sources:
            episode,fb = json.loads(row[0]),json.loads(row[1])
            if fb["input"]["verdict"] != "accept":
                result.append({"source_id": episode["task_id"], "source_type": "episode", "version": 1, "conditions": fb["conditions"],
                               "blocked_target": episode_target(episode), "confirmed": False})
        for relation in self.relationships(owner):
            if len(relation["consents"]) != 2 or relation["expires_at"] <= now() or relation["device_id"] != task["device_id"]:
                continue
            for agreement in relation["agreements"]:
                if len(agreement["consents"]) == 2:
                    result.append({"source_id": agreement["id"], "source_type": "agreement", "version": agreement["version"],
                                   "relationship_id": relation["id"], "conditions": agreement["conditions"], "confirmed": True,
                                   "blocked_target": agreement["blocked_target"], "expires_at": relation["expires_at"]})
        return result

    @staticmethod
    def _invalidate(db, owners, detail, *, exclude_task=None):
        for owner in owners:
            for row in db.execute("SELECT data FROM tasks WHERE owner=?", (owner,)).fetchall():
                task = json.loads(row[0])
                if task["status"] in ("PENDING_AUTHORIZATION", "PENDING_CONFIRMATION") and task["request_id"] != exclude_task:
                    task.update(status="DENIED", outcome="PolicyChanged", detail=detail)
                    # No automatic execution or changed target on policy updates.
                    record_task(db, owner, task, json.loads(row[0]))
                    db.execute("UPDATE tasks SET data=? WHERE owner=? AND id=?", (json.dumps(task, ensure_ascii=False), owner, task["request_id"]))
