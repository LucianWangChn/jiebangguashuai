"""Short-lived, owner/session/scene scoped conversation facts and source lookup."""
from __future__ import annotations

import json

from .domain import AppError, now


def initialize_dialogue(db):
    db.execute("""CREATE TABLE IF NOT EXISTS dialogue_conditions (
        owner TEXT NOT NULL, session TEXT NOT NULL, data TEXT NOT NULL,
        PRIMARY KEY(owner,session))""")


class DialogueStore:
    def latest_turn(self, owner: str, session: str, *, exclude: str = "") -> dict | None:
        with self.db() as db:
            row = db.execute("SELECT data FROM tasks WHERE owner=? AND session=? AND id!=? ORDER BY rowid DESC LIMIT 1", (owner, session, exclude)).fetchone()
            return json.loads(row[0]) if row else None

    def recent_turns(self, owner: str, session: str, *, exclude: str) -> list[dict]:
        with self.db() as db:
            rows = db.execute("SELECT id,data FROM tasks WHERE owner=? AND session=? AND id!=? AND updated_at>? ORDER BY rowid DESC LIMIT 6", (owner, session, exclude, now() - 1800)).fetchall()
            result = []
            for row in reversed(rows):
                value = json.loads(row["data"])
                if db.execute("SELECT 1 FROM erased_episodes WHERE owner=? AND task_id=?", (owner, row["id"])).fetchone():
                    continue
                result.append({"kind": value["kind"], "status": value["status"], "outcome": value.get("outcome"),
                    "scene_name": value.get("memory", {}).get("spec", {}).get("name", ""),
                    "clarification_kind": (value.get("clarification") or {}).get("kind")})
            return result

    def latest_action(self, owner: str, session: str) -> dict | None:
        with self.db() as db:
            rows = db.execute("SELECT id,data FROM tasks WHERE owner=? AND session=? AND updated_at>? ORDER BY updated_at DESC,rowid DESC",
                              (owner, session, now() - 1800)).fetchall()
            for row in rows:
                task = json.loads(row["data"])
                if task.get("kind") == "action" and task.get("memory") and not db.execute("SELECT 1 FROM erased_episodes WHERE owner=? AND task_id=?", (owner, row["id"])).fetchone():
                    return task
        return None

    def pending_dialogue(self, owner: str, session: str) -> dict | None:
        with self.db() as db:
            for row in db.execute("SELECT data FROM tasks WHERE owner=? AND session=? ORDER BY rowid DESC", (owner, session)):
                task = json.loads(row[0])
                if task.get("kind") == "dialogue" and task["status"] == "PENDING_CONFIRMATION" and task["expires_at"] > now():
                    return task
        return None

    def confirmed_conditions(self, owner: str, session: str, scene_id: str) -> dict | None:
        with self.db() as db:
            row = db.execute("SELECT data FROM dialogue_conditions WHERE owner=? AND session=?", (owner, session)).fetchone()
            if row:
                value = json.loads(row[0])
                if value["scene_id"] == scene_id and value["expires_at"] > now():
                    return value
        return None

    def clear_conditions(self, owner: str, session: str):
        with self.db() as db:
            db.execute("DELETE FROM dialogue_conditions WHERE owner=? AND session=?", (owner, session))

    def remember_conditions(self, owner: str, session: str, scene_id: str, source_task: str, facts: dict) -> dict:
        value = {"scene_id": scene_id, "source_task_id": source_task, "conditions": facts,
                 "source": "USER_CONFIRMED_DIALOGUE", "confirmed_at": now(), "expires_at": now() + 300}
        with self.db() as db:
            if not db.execute("SELECT 1 FROM scenes WHERE owner=? AND id=? AND enabled=1", (owner, scene_id)).fetchone():
                raise AppError("关联场景已删除或停用。", 409, "STALE_MEMORY")
            db.execute("INSERT INTO dialogue_conditions VALUES (?,?,?) ON CONFLICT(owner,session) DO UPDATE SET data=excluded.data",
                       (owner, session, json.dumps(value)))
        return value

    def check_condition_source(self, owner: str, task: dict):
        source = task.get("condition_context")
        if source and self.confirmed_conditions(owner, task["session_id"], task["memory"]["id"]) != source:
            raise AppError("本次条件已变化或过期，请重新核对后生成计划。", 409, "STALE_CONDITIONS")

    def feedback_for(self, owner: str, task_id: str) -> dict | None:
        with self.db() as db:
            row = db.execute("SELECT data FROM feedback WHERE owner=? AND task_id=?", (owner, task_id)).fetchone()
            return json.loads(row[0]) if row else None

    def rule_from_feedback(self, owner: str, task_id: str) -> dict:
        import uuid
        with self.db() as db:
            row = db.execute("SELECT e.scene_id,e.data AS episode,f.data AS feedback FROM episodes e JOIN feedback f ON e.owner=f.owner AND e.task_id=f.task_id WHERE e.owner=? AND e.task_id=?", (owner, task_id)).fetchone()
            if row is None:
                raise AppError("找不到可引用的反馈经历，请先说明是哪次安排。", 404, "NOT_FOUND")
            episode, fb = json.loads(row["episode"]), json.loads(row["feedback"])
            facts = fb["conditions"]
            if fb["input"]["verdict"] == "accept" or not facts or any(v is None for v in facts.values()):
                raise AppError("这次反馈缺少明确的适用条件，不能形成长期规律。", 409, "RULE_CONDITION_UNKNOWN")
            if fb["rule_id"]:
                existing = db.execute("SELECT data FROM experience_rules WHERE owner=? AND id=?", (owner, fb["rule_id"])).fetchone()
                if existing:
                    return json.loads(existing[0])
            rule = {"id": "rule_" + uuid.uuid4().hex, "scene_id": row["scene_id"], "source_task_id": task_id,
                    "conditions": facts, "blocked_target": episode["plan"][-1]["value"], "state": "CANDIDATE", "version": 1,
                    "effect": "ASK_BEFORE_ACTION", "created_at": now()}
            db.execute("INSERT INTO experience_rules VALUES (?,?,?,?)", (rule["id"], owner, row["scene_id"], json.dumps(rule)))
            fb["rule_id"] = rule["id"]
            db.execute("UPDATE feedback SET data=? WHERE owner=? AND task_id=?", (json.dumps(fb, ensure_ascii=False), owner, task_id))
            return rule
