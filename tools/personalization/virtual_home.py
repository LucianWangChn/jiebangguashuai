"""Explicit software household. Never a physical-device or IoTDA provider."""
from __future__ import annotations

from .language import command_text, power_command
from .provenance import capture

import hashlib
import json
import re
from datetime import datetime, timezone

from .domain import AppError, identifier, now, steps
from .learning import conditions, condition_state
from .policy import policy_token
from .household import DEVICES, CATALOG, SPACES, initial, validate_change


ROOMS = (
    {"id": "living", "name": "客厅", "device_id": "virtual-living-light", "label": "客厅主灯"},
    {"id": "study", "name": "书房", "device_id": "virtual-study-light", "label": "阅读灯"},
    {"id": "bedroom", "name": "卧室", "device_id": "virtual-bedroom-light", "label": "床头灯"},
    {"id": "kitchen", "name": "厨房", "device_id": "virtual-kitchen-light", "label": "厨房灯"},
)


class VirtualHome:
    execution_mode = "virtual_home"

    def __init__(self, store):
        self.store = store
        with store.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS virtual_devices (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS virtual_commands (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS virtual_capabilities (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS virtual_appliances (id TEXT PRIMARY KEY, data TEXT NOT NULL);
            """)
            for room in ROOMS:
                value = {**room, "power": "OFF", "control_mode": "AUTO", "brightness": 50,
                         "online": True, "seq": 0, "source": "SIMULATED"}
                db.execute("INSERT OR IGNORE INTO virtual_devices VALUES (?,?)", (room["device_id"], json.dumps(value, ensure_ascii=False)))

            for definition in DEVICES:
                value=initial(definition)
                db.execute("INSERT OR IGNORE INTO virtual_appliances VALUES (?,?)",(definition['device_id'],json.dumps(value,ensure_ascii=False)))

    def appliance(self, device_id):
        if device_id not in CATALOG:raise AppError("虚拟设备不存在。",404,"NOT_FOUND")
        with self.store.db() as db:
            value=json.loads(db.execute("SELECT data FROM virtual_appliances WHERE id=?",(device_id,)).fetchone()[0])
        definition=CATALOG[device_id]
        if definition['legacy']:
            legacy=self.state(device_id)
            value.update(power=legacy['power'],online=legacy['online'],seq=legacy['seq'])
            value['settings']['brightness']=legacy['brightness']
        return {**{k:v for k,v in definition.items() if k not in ('defaults','legacy')},**value}

    def apply_batch(self, request_id, principal, actions):
        for a in actions:validate_change(CATALOG[a['device_id']],a['change'])
        fingerprint=hashlib.sha256(json.dumps([principal,actions],sort_keys=True).encode()).hexdigest()
        with self.store.db() as db:
            prior=db.execute("SELECT * FROM virtual_commands WHERE id=?",(request_id,)).fetchone()
            if prior:
                if prior['fingerprint']!=fingerprint:raise AppError('动作标识冲突。',409,'REQUEST_ID_CONFLICT')
                return json.loads(prior['data'])
            prepared=[]
            for a in actions:
                did=a['device_id'];d=CATALOG[did]
                value=json.loads(db.execute("SELECT data FROM virtual_appliances WHERE id=?",(did,)).fetchone()[0])
                legacy=None
                if d['legacy']:
                    legacy=json.loads(db.execute("SELECT data FROM virtual_devices WHERE id=?",(did,)).fetchone()[0])
                    value.update(power=legacy['power'],online=legacy['online'],seq=legacy['seq'])
                    value['settings']['brightness']=legacy['brightness']
                if not value['online']:raise AppError('设备离线，整个计划未执行。',409,'VIRTUAL_OFFLINE')
                change=a['change'];value['power']=change.get('power',value['power']);value['settings'].update(change.get('settings',{}));value['seq']+=1
                prepared.append((did,value,legacy))
            for did,value,legacy in prepared:
                db.execute("UPDATE virtual_appliances SET data=? WHERE id=?",(json.dumps(value,ensure_ascii=False),did))
                if legacy:
                    legacy.update(power=value['power'],brightness=value['settings']['brightness'],seq=value['seq'])
                    db.execute("UPDATE virtual_devices SET data=? WHERE id=?",(json.dumps(legacy,ensure_ascii=False),did))
            result={'status':'SUCCESS','source':'SIMULATED','devices':[v for _,v,_ in prepared]}
            db.execute("INSERT INTO virtual_commands VALUES (?,?,?)",(request_id,fingerprint,json.dumps(result,ensure_ascii=False)))
        for a in actions:
            current=self.appliance(a['device_id']);change=a['change']
            if ('power' in change and current['power']!=change['power']) or any(current['settings'][k]!=v for k,v in change.get('settings',{}).items()):raise AppError('回读不一致。')
        return result

    def state(self, device_id):
        with self.store.db() as db:
            row = db.execute("SELECT data FROM virtual_devices WHERE id=?", (device_id,)).fetchone()
        if not row:
            raise AppError("虚拟设备不存在。", 404, "NOT_FOUND")
        return json.loads(row[0])

    def view(self, identity):
        devices = [self.state(r["device_id"]) for r in ROOMS if r["device_id"] in identity["device_ids"]]
        with self.store.db() as db:
            caps = [json.loads(r[0]) for r in db.execute("SELECT data FROM virtual_capabilities")]
        return {"source": "SIMULATED", "schema_version": "virtual-home-1", "rooms": devices,
                "capabilities": [{k: c[k] for k in ("id", "label", "source_job_id", "source_sha256")} for c in caps],
                "spaces": [{"id":rid,"name":name} for rid,name in SPACES if any(d['room_id']==rid and d['device_id'] in identity['device_ids'] for d in DEVICES)],
                "devices": [self.appliance(d['device_id']) for d in DEVICES if d['device_id'] in identity['device_ids']],
                "notice": "本机虚拟家庭 · 状态持久保存，不代表实体设备或云部署。"}

    def snapshot(self, device_id):
        state = self.state(device_id)
        return {"device_id": device_id, "profile": "lighting", "schema_version": "0.1-rc1", "source": "SIMULATED",
                "snapshot": {"gateway": {"availability": "ONLINE" if state["online"] else "OFFLINE", "last_state_age_ms": 0,
                "received_at": datetime.now(timezone.utc).isoformat()}, "device": {"device_id": device_id,
                "boot_id": "virtual-household-v1", "seq": state["seq"], "control_mode": state["control_mode"],
                "actuators": {"light": {"reported": {"power": state["power"], "brightness": state["brightness"]}}}}}}

    def execute(self, request_id, device_id, principal, text):
        if text in ("开灯", "关灯"):
            change = {"power": "ON" if text == "开灯" else "OFF"}
        elif text in ("将灯光控制模式切换为 AUTO", "将灯光控制模式切换为 REMOTE"):
            change = {"control_mode": text.rsplit(" ", 1)[-1]}
        else:
            raise AppError("虚拟灯不支持此命令。")
        return self.mutate(request_id, device_id, principal, change)

    def mutate(self, request_id, device_id, principal, change):
        fingerprint = hashlib.sha256(json.dumps([device_id, principal, change], sort_keys=True).encode()).hexdigest()
        with self.store.db() as db:
            previous = db.execute("SELECT * FROM virtual_commands WHERE id=?", (request_id,)).fetchone()
            if previous:
                if previous["fingerprint"] != fingerprint:
                    raise AppError("虚拟动作标识冲突。", 409, "REQUEST_ID_CONFLICT")
                return json.loads(previous["data"])
            row = db.execute("SELECT data FROM virtual_devices WHERE id=?", (device_id,)).fetchone()
            if not row:
                raise AppError("虚拟设备不存在。", 404, "NOT_FOUND")
            state = json.loads(row[0])
            if not state["online"]:
                raise AppError("虚拟设备离线，没有执行。", 409, "VIRTUAL_OFFLINE")
            if set(change) - {"power", "control_mode", "brightness"}:
                raise AppError("未知虚拟状态字段。")
            if "brightness" in change and (type(change["brightness"]) is not int or not 0 <= change["brightness"] <= 100):
                raise AppError("亮度必须是 0–100 的整数。")
            if "power" in change and change["power"] not in ("ON", "OFF"):
                raise AppError("灯光状态无效。")
            if "control_mode" in change and change["control_mode"] not in ("AUTO", "REMOTE"):
                raise AppError("灯光模式无效。")
            state.update(change, seq=state["seq"] + 1)
            db.execute("UPDATE virtual_devices SET data=? WHERE id=?", (json.dumps(state, ensure_ascii=False), device_id))
            # State and receipt commit atomically. Repeated child IDs never reapply a change.
            result = {"request_id": request_id, "device_id": device_id, "status": "SUCCESS", "source": "SIMULATED",
                      "snapshot": self._snapshot_state(state)}
            db.execute("INSERT INTO virtual_commands VALUES (?,?,?)", (request_id, fingerprint, json.dumps(result)))
            return result

    @staticmethod
    def _snapshot_state(state):
        return {"source": "SIMULATED", "device_id": state["device_id"], "profile": "lighting", "schema_version": "0.1-rc1",
                "snapshot": {"gateway": {"availability": "ONLINE", "last_state_age_ms": 0,
                "received_at": datetime.now(timezone.utc).isoformat()}, "device": {"device_id": state["device_id"],
                "boot_id": "virtual-household-v1", "seq": state["seq"], "control_mode": state["control_mode"],
                "actuators": {"light": {"reported": {"power": state["power"], "brightness": state["brightness"]}}}}}}


class HomeWorkflow:
    """Direct virtual controls share the durable task store and independent consent gate."""

    def __init__(self, app, home, development):
        self.app, self.home, self.development = app, home, development

    def submit(self, identity, body):
        text = body.get("text", "")
        if not isinstance(text, str):
            return None
        compact = command_text(text)
        if compact is None:
            return None
        device = body.get("device_id", "")
        mentioned = [r for r in ROOMS if r["name"] in compact]
        if len(mentioned) > 1:
            return None
        if mentioned:
            device = mentioned[0]["device_id"]
            compact = compact.replace(mentioned[0]["name"], "").replace("的", "")
        compact = re.sub(r"^(?:请|帮我|麻烦)(?:把)?", "", compact)
        power = {"开灯": "ON", "打开灯": "ON", "开启灯光": "ON", "把灯打开": "ON", "打开": "ON",
                 "关灯": "OFF", "关闭灯": "OFF", "把灯关掉": "OFF", "关掉灯": "OFF", "关闭": "OFF",
                 "恢复自动": "AUTO", "灯光恢复自动": "AUTO"}.get(compact)
        power = power or power_command(compact, r'灯|灯光')
        match = re.fullmatch(r"(?:把)?(?:灯|灯光)?亮度(?:调到|调为|设置为)(\d{1,3})[%％]?", compact)
        if power is None and not match:
            return None
        if set(body) - {"request_id", "session_id", "text", "principal", "device_id", "conditions"}:
            raise AppError("虚拟控制请求字段无效。")
        owner = self.app._principal(identity, body)
        self.app.device(identity, device)
        facts = conditions(body.get("conditions", {}))
        request_id, session = identifier(body.get("request_id")), identifier(body.get("session_id", "default"))
        value = int(match[1]) if match else power
        if match and not 0 <= value <= 100:
            raise AppError("亮度必须在 0–100 之间。")
        fingerprint = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self.app.lock:
            task = self.app._task(request_id, device)
            old = self.app.store.reserve(owner, task, fingerprint, session)
            if old:
                return old
            task.update(kind="virtual_action", session_id=session, conditions=facts, command="brightness" if match else "lighting",
                        value=value, source="SIMULATED", execution_mode="virtual_home", memory={}, retrieval=[], provenance=capture(text))
            if match and not self.development.active():
                task.update(kind="capability_gap", status="NEEDS_INPUT", outcome="CapabilityMissing", capability="brightness",
                            detail="当前虚拟灯支持开关和自动模式，尚未安装亮度调节。可以交给码道开发，经测试和确认接入后再重新提出动作。")
                task["trace"].append({"stage": "capability", "detail": "实际能力注册表中没有亮度调节；没有改变灯光。"})
            else:
                task["plan"] = ([{"kind": "brightness", "value": value, "text": f"把虚拟灯亮度调到 {value}%（不改变开关）"}]
                                if match else steps(value))
                task.update(policy_token=self._policy_token(identity, task))
                if self._blocked(identity, task):
                    task.update(status="NEEDS_INPUT", outcome="SharedConstraint", detail="已确认共同约定要求先核对休息情况；本次虚拟动作已冻结。请使用场景对话核对条件，或重新明确本次条件。")
                elif not self.home.state(device)["online"]:
                    task.update(status="NEEDS_INPUT", outcome="VIRTUAL_OFFLINE", detail="虚拟设备离线，没有生成可执行动作。")
                else:
                    task.update(status="PENDING_AUTHORIZATION", outcome="PendingAuthorization", detail="计划已就绪。确认后仅改变本机虚拟家庭状态。")
                    if match:
                        task["capability_sha256"] = self.development.active()["source_sha256"]
                task["trace"].append({"stage": "planning", "detail": "已检查目标设备、实际能力与双方确认的共同约定。"})
            return self.app.store.put_task(owner, task)

    def _inputs(self, identity, task):
        proxy = {**task, "memory": {"id": "virtual-direct-control"}}
        return self.app.store.policy_inputs(identity["id"], proxy)

    def _policy_token(self, identity, task):
        return policy_token(self._inputs(identity, task))

    def _blocked(self, identity, task):
        target = "ON" if task["command"] == "brightness" and task["value"] > 0 else "OFF" if task["command"] == "brightness" else task["value"]
        blocked = False
        for item in self._inputs(identity, task):
            if item["blocked_target"] != target:
                continue
            state = condition_state(item["conditions"], task["conditions"])
            task["retrieval"].append({**item, "condition_state": state, "use": "EXCLUDED" if state == "EXCLUDED" else "CLARIFY"})
            blocked |= item["confirmed"] and state != "EXCLUDED"
        return blocked

    def authorize(self, identity, body):
        if set(body) - {"request_id", "approved", "principal"} or type(body.get("approved")) is not bool:
            raise AppError("授权请求无效。")
        owner = self.app._principal(identity, body)
        with self.app.lock:
            task = self.app.store.task(owner, identifier(body.get("request_id")))
            if task.get("kind") != "virtual_action":
                return None
            if "decision" in task:
                if task["decision"] != body["approved"]:
                    raise AppError("与已有授权冲突。", 409, "AUTHORIZATION_CONFLICT")
                return task
            if task["status"] != "PENDING_AUTHORIZATION":
                return task
            task["decision"] = body["approved"]
            if not body["approved"]:
                task.update(status="DENIED", detail="已取消，虚拟设备未变化。", outcome="Denied")
            elif task["expires_at"] <= now():
                task.update(status="DENIED", detail="计划已过期。", outcome="Expired")
            else:
                self.app.device(identity, task["device_id"])
                if task["policy_token"] != self._policy_token(identity, task) or self._blocked(identity, task):
                    task.update(status="DENIED", detail="共同约定已变化或尚待核对，请重新规划。", outcome="STALE_POLICY")
                else:
                    task.update(status="EXECUTING", detail="正在执行已授权的虚拟动作。")
                    self.app.store.put_task(owner, task)
                    try:
                        if task["command"] == "brightness":
                            change = self.development.apply(self.home.state(task["device_id"]), task["value"], task["capability_sha256"])
                            result = self.home.mutate(task["request_id"], task["device_id"], owner, change)
                        else:
                            for index, step in enumerate(task["plan"]):
                                result = self.home.execute(task["request_id"] + "_" + str(index), task["device_id"], owner, step["text"])
                        observed = result["snapshot"]["snapshot"]["device"]
                        actual = observed["actuators"]["light"]["reported"]
                        verified = actual["brightness"] == task["value"] if task["command"] == "brightness" else (
                            observed["control_mode"] == "AUTO" if task["value"] == "AUTO" else actual["power"] == task["value"])
                        if not verified:
                            raise AppError("虚拟状态回读不匹配。")
                        task.update(status="SUCCESS", snapshot=result["snapshot"], outcome="VerifiedVirtualState", detail="已完成授权计划，虚拟状态回读一致。")
                        task["trace"].extend([{"stage": "tool", "detail": "已执行本任务授权的虚拟能力。"},
                                              {"stage": "readback", "detail": f"虚拟设备序号 {observed['seq']}；目标状态已核对。"}])
                    except Exception:
                        task.update(status="UNKNOWN", outcome="VIRTUAL_UNKNOWN", detail="本次结果待核查，不会自动重复动作。")
            return self.app.store.put_task(owner, task)
