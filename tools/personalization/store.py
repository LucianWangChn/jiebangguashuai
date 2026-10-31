from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

from .domain import AppError, alias_phrase, normalize_phrase, now, spec
from .learning import LearningStore, initialize, record_task
from .dialogue_store import DialogueStore, initialize_dialogue


class MemoryStore(LearningStore, DialogueStore):
    """One transactional writer; identities come from authentication, not model output."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.lock = threading.RLock()
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS scenes (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL,
                    spec TEXT NOT NULL, source TEXT NOT NULL, version INTEGER NOT NULL,
                    enabled INTEGER NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
                    UNIQUE(owner, name));
                CREATE TABLE IF NOT EXISTS tasks (
                    owner TEXT NOT NULL, id TEXT NOT NULL, fingerprint TEXT NOT NULL,
                    session TEXT NOT NULL, data TEXT NOT NULL, updated_at INTEGER NOT NULL,
                    PRIMARY KEY(owner,id));
                CREATE TABLE IF NOT EXISTS sessions (
                    owner TEXT NOT NULL, id TEXT NOT NULL, scene TEXT NOT NULL, updated_at INTEGER NOT NULL,
                    PRIMARY KEY(owner,id));
                CREATE TABLE IF NOT EXISTS audit (
                    owner TEXT NOT NULL, action TEXT NOT NULL, record_id TEXT NOT NULL, at INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS aliases (
                    owner TEXT NOT NULL, scene_id TEXT NOT NULL, phrase TEXT NOT NULL, normalized TEXT NOT NULL,
                    PRIMARY KEY(owner, normalized));
            """)
            initialize(db)
            initialize_dialogue(db)
            # A crashed process may have already reached the upstream. Never replay it.
            for row in db.execute("SELECT owner,id,data FROM tasks").fetchall():
                task = json.loads(row["data"])
                if task["status"] in ("RUNNING", "EXECUTING"):
                    task.update(status="UNKNOWN", detail="服务曾中断；执行结果待核实，不会自动重放。")
                    self._put_task(db, row["owner"], task)

    @contextmanager
    def db(self):
        with self.lock:
            db = sqlite3.connect(self.path, timeout=10)
            db.row_factory = sqlite3.Row
            try:
                db.execute("PRAGMA secure_delete=ON")
                db.execute("BEGIN IMMEDIATE")
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
            finally:
                db.close()

    @staticmethod
    def _scene(db, row) -> dict:
        return {"id": row["id"], "spec": json.loads(row["spec"]), "source": row["source"],
                "version": row["version"], "enabled": bool(row["enabled"]),
                "created_at": row["created_at"], "updated_at": row["updated_at"],
                "aliases": [r[0] for r in db.execute("SELECT phrase FROM aliases WHERE owner=? AND scene_id=? ORDER BY normalized", (row["owner"], row["id"]))]}

    def list(self, owner: str) -> list[dict]:
        with self.db() as db:
            return [self._scene(db, r) for r in db.execute("SELECT * FROM scenes WHERE owner=? ORDER BY updated_at DESC,id", (owner,)).fetchall()]

    def get(self, owner: str, record_id: str) -> dict:
        with self.db() as db:
            row = db.execute("SELECT * FROM scenes WHERE owner=? AND id=?", (owner, record_id)).fetchone()
            if row is None:
                raise AppError("记录不存在。", 404, "NOT_FOUND")
            return self._scene(db, row)

    def find(self, owner: str, name: str) -> dict | None:
        return next((r for r in self.list(owner) if r["spec"]["name"].casefold() == name.casefold()), None)

    def save(self, owner: str, value: dict, source: str, expected: int) -> dict:
        value = spec(value)
        with self.db() as db:
            old = db.execute("SELECT * FROM scenes WHERE owner=? AND name=?", (owner, value["name"].casefold())).fetchone()
            actual = old["version"] if old else 0
            if expected != actual:
                raise AppError("记忆已变化，请重新生成草案。", 409, "STALE_MEMORY")
            normalized_name = normalize_phrase(value["name"])
            alias = db.execute("SELECT scene_id FROM aliases WHERE owner=? AND normalized=?", (owner, normalized_name)).fetchone()
            other_names = [normalize_phrase(json.loads(r["spec"])["name"]) for r in db.execute("SELECT id,spec FROM scenes WHERE owner=?", (owner,)) if old is None or r["id"] != old["id"]]
            if alias or normalized_name in other_names:
                raise AppError("场景名称与现有表达或场景冲突。", 409, "ALIAS_CONFLICT")
            if old is None and db.execute("SELECT count(*) FROM scenes WHERE owner=?", (owner,)).fetchone()[0] >= 50:
                raise AppError("场景数量已达上限。", 409, "MEMORY_LIMIT")
            record_id, stamp = old["id"] if old else "mem_" + uuid.uuid4().hex, now()
            db.execute("INSERT INTO scenes VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(owner,name) DO UPDATE SET spec=excluded.spec,source=excluded.source,version=excluded.version,enabled=1,updated_at=excluded.updated_at",
                       (record_id, owner, value["name"].casefold(), json.dumps(value, ensure_ascii=False), source[:240],
                        actual + 1, 1, old["created_at"] if old else stamp, stamp))
            db.execute("INSERT INTO audit VALUES (?,?,?,?)", (owner, "update" if old else "create", record_id, stamp))
            return self._scene(db, db.execute("SELECT * FROM scenes WHERE id=?", (record_id,)).fetchone())

    def toggle(self, owner: str, record_id: str, enabled: bool, expected: int) -> dict:
        if type(enabled) is not bool or type(expected) is not int:
            raise AppError("停用参数无效。")
        with self.db() as db:
            row = db.execute("SELECT * FROM scenes WHERE owner=? AND id=?", (owner, record_id)).fetchone()
            if row is None:
                raise AppError("记录不存在。", 404, "NOT_FOUND")
            record = self._scene(db, row)
            if record["version"] != expected:
                raise AppError("记忆已变化，请刷新。", 409, "STALE_MEMORY")
            db.execute("UPDATE scenes SET enabled=?,version=version+1,updated_at=? WHERE id=? AND owner=?",
                       (int(enabled), now(), record_id, owner))
            return self._scene(db, db.execute("SELECT * FROM scenes WHERE id=?", (record_id,)).fetchone())

    def change_alias(self, owner: str, record_id: str, phrase: str, expected: int, remove: bool = False) -> dict:
        phrase = alias_phrase(phrase)
        normalized = normalize_phrase(phrase)
        if type(expected) is not int:
            raise AppError("记忆版本无效。")
        with self.db() as db:
            row = db.execute("SELECT * FROM scenes WHERE owner=? AND id=?", (owner, record_id)).fetchone()
            if row is None:
                raise AppError("记录不存在。", 404, "NOT_FOUND")
            if row["version"] != expected:
                raise AppError("记忆已变化，请刷新后再编辑关联。", 409, "STALE_MEMORY")
            if remove:
                count = db.execute("DELETE FROM aliases WHERE owner=? AND scene_id=? AND normalized=?", (owner, record_id, normalized)).rowcount
                if count != 1:
                    raise AppError("关联不存在。", 404, "NOT_FOUND")
            else:
                names = [normalize_phrase(json.loads(r[0])["name"]) for r in db.execute("SELECT spec FROM scenes WHERE owner=?", (owner,))]
                if normalized in names or db.execute("SELECT 1 FROM aliases WHERE owner=? AND normalized=?", (owner, normalized)).fetchone():
                    raise AppError("这句话已关联场景，请使用另一种表达。", 409, "ALIAS_CONFLICT")
                if db.execute("SELECT count(*) FROM aliases WHERE owner=? AND scene_id=?", (owner, record_id)).fetchone()[0] >= 8:
                    raise AppError("每个场景最多关联 8 种表达。", 409, "ALIAS_LIMIT")
                db.execute("INSERT INTO aliases VALUES (?,?,?,?)", (owner, record_id, phrase, normalized))
            db.execute("UPDATE scenes SET version=version+1,updated_at=? WHERE owner=? AND id=?", (now(), owner, record_id))
            db.execute("INSERT INTO audit VALUES (?,?,?,?)", (owner, "unlink" if remove else "link", record_id, now()))
            result = self._scene(db, db.execute("SELECT * FROM scenes WHERE owner=? AND id=?", (owner, record_id)).fetchone())
            # Remove stale alias contents from historical task copies as well.
            if remove:
                for r in db.execute("SELECT data FROM tasks WHERE owner=?", (owner,)).fetchall():
                    task = json.loads(r["data"])
                    if task.get("memory", {}).get("id") == record_id:
                        task["memory"]["aliases"] = result["aliases"]
                        if normalized in normalize_phrase((task.get('provenance') or {}).get('text') or ''):
                            task.pop('provenance', None)
                        self._put_task(db, owner, task)
            return result

    def delete(self, owner: str, record_id: str) -> None:
        with self.db() as db:
            if db.execute("SELECT 1 FROM scenes WHERE owner=? AND id=?", (owner, record_id)).fetchone() is None:
                raise AppError("记录不存在。", 404, "NOT_FOUND")
            db.execute("DELETE FROM scenes WHERE owner=? AND id=?", (owner, record_id))
            db.execute("DELETE FROM aliases WHERE owner=? AND scene_id=?", (owner, record_id))
            db.execute("DELETE FROM sessions WHERE owner=? AND scene=?", (owner, record_id))
            db.execute("DELETE FROM dialogue_conditions WHERE owner=? AND json_extract(data,'$.scene_id')=?", (owner, record_id))
            db.execute("DELETE FROM feedback WHERE owner=? AND task_id IN (SELECT task_id FROM episodes WHERE owner=? AND scene_id=?)", (owner, owner, record_id))
            db.execute("DELETE FROM episodes WHERE owner=? AND scene_id=?", (owner, record_id))
            db.execute("DELETE FROM experience_rules WHERE owner=? AND scene_id=?", (owner, record_id))
            for row in db.execute("SELECT data FROM tasks WHERE owner=?", (owner,)).fetchall():
                task = json.loads(row["data"])
                if task.get("memory", {}).get("id") == record_id or record_id in task.get("clarification_versions", {}):
                    if task["status"] in ("PENDING_AUTHORIZATION", "PENDING_CONFIRMATION"):
                        task["status"] = "DENIED"
                    task.update(detail="关联记忆已删除。", memory={}, plan=[], trace=[], events=[], retrieval=[], corrections=[], candidate=None, source="", dialogue=None, condition_context=None, clarification=None, clarification_versions={}, continuation=None, requested_goal=None)
                    task.pop('provenance', None)
                    self._put_task(db, owner, task)
            db.execute("INSERT INTO audit VALUES (?,?,?,?)", (owner, "delete", record_id, now()))

    def context(self, owner: str, session: str) -> dict | None:
        with self.db() as db:
            row = db.execute("SELECT scene FROM sessions WHERE owner=? AND id=? AND updated_at>?", (owner, session, now() - 1800)).fetchone()
        if row:
            try:
                return self.get(owner, row["scene"])
            except AppError:
                pass
        return None

    def remember_context(self, owner: str, session: str, record_id: str) -> None:
        with self.db() as db:
            db.execute("INSERT INTO sessions VALUES (?,?,?,?) ON CONFLICT(owner,id) DO UPDATE SET scene=excluded.scene,updated_at=excluded.updated_at", (owner, session, record_id, now()))

    def task(self, owner: str, request_id: str) -> dict:
        with self.db() as db:
            row = db.execute("SELECT data FROM tasks WHERE owner=? AND id=?", (owner, request_id)).fetchone()
            if row is None:
                raise AppError("任务不存在。", 404, "NOT_FOUND")
            return json.loads(row["data"])

    def reserve(self, owner: str, task: dict, fingerprint: str, session: str, preserve_pending: str | None = None) -> dict | None:
        with self.db() as db:
            old = db.execute("SELECT * FROM tasks WHERE owner=? AND id=?", (owner, task["request_id"])).fetchone()
            if old:
                if old["fingerprint"] != fingerprint:
                    raise AppError("请求标识已被其他内容使用。", 409, "REQUEST_ID_CONFLICT")
                return json.loads(old["data"])
            # New intent supersedes pending work, never pretends to cancel running work.
            for row in db.execute("SELECT data FROM tasks WHERE owner=? AND session=?", (owner, session)).fetchall():
                previous = json.loads(row["data"])
                if previous["status"] in ("PENDING_AUTHORIZATION", "PENDING_CONFIRMATION") and previous["request_id"] != preserve_pending:
                    previous.update(status="DENIED", detail="已有新的会话请求，旧计划已取消。")
                    self._put_task(db, owner, previous)
            db.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?)", (owner, task["request_id"], fingerprint, session, json.dumps(task, ensure_ascii=False), now()))
            return None

    @staticmethod
    def _put_task(db, owner: str, task: dict) -> None:
        row = db.execute("SELECT data FROM tasks WHERE owner=? AND id=?", (owner, task["request_id"])).fetchone()
        previous = json.loads(row[0]) if row else {}
        if previous.get("memory") and not task.get("memory"):
            previous = {}
        record_task(db, owner, task, previous)
        db.execute("UPDATE tasks SET data=?,updated_at=? WHERE owner=? AND id=?",
                   (json.dumps(task, ensure_ascii=False), now(), owner, task["request_id"]))

    def put_task(self, owner: str, task: dict) -> dict:
        with self.db() as db:
            self._put_task(db, owner, task)
        return task
