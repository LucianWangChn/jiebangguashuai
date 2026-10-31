from __future__ import annotations

import argparse
import collections
import hmac
import json
import os
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .app import PersonalizationApp
from .domain import AppError, identifier
from .planner import AgentArtsPlanner, LocalPlanner
from .store import MemoryStore
from .upstream import ProductAgent, fresh_snapshot
from .dialogue import AgentArtsUnderstanding, LocalUnderstanding
from .maas import MaaSUnderstanding
from .virtual_home import VirtualHome, HomeWorkflow, ROOMS
from .development import DevelopmentManager
from .household import DEVICES, DeviceWorkflow
from .energy_flow import EnergyWorkflow
from .examples import load_examples


ROOT = Path(__file__).resolve().parents[2]
ASSETS = Path(__file__).with_name("web")


class StoreLease:
    """OS file lock released on crash; prevents a second CLI from recovering a live writer."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = path.with_suffix(path.suffix + ".lock").open("a+b")
        try:
            self.file.seek(0, 2)
            if self.file.tell() == 0:
                self.file.write(b"0"); self.file.flush()
            self.file.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise AppError("该记忆库已由另一个应用进程使用，请先停止原进程。") from None

    def close(self):
        self.file.close()


class PersonalizationServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, app: PersonalizationApp, identities: list[dict], preview: bool):
        self.app, self.identities, self.preview = app, validate_identities(identities), preview
        self.home = app.upstream if isinstance(app.upstream, VirtualHome) else None
        self.development = DevelopmentManager(app.store, ROOT, self.home) if self.home else None
        self.home_workflow = HomeWorkflow(app, self.home, self.development) if self.home else None
        self.device_workflow = DeviceWorkflow(app,self.home,self.development) if self.home else None
        self.energy_workflow = EnergyWorkflow(app,self.home,self.development,self.device_workflow) if self.home else None
        self.simulation_examples = load_examples(ROOT / '.local/simulation-examples/graph.json')
        self.app.identity_catalog = {u["id"]: {k: v for k, v in u.items() if k != "token"} for u in self.identities}
        self.rate_lock = threading.Lock()
        self.rates: dict[str, collections.deque] = {}
        super().__init__(address, PersonalizationHandler)

    def authenticate(self, authorization: str) -> dict:
        token = authorization.removeprefix("Bearer ") if authorization.startswith("Bearer ") else ""
        for identity in self.identities:
            if hmac.compare_digest(token.encode(), identity["token"].encode()):
                return {k: v for k, v in identity.items() if k != "token"}
        raise AppError("登录凭据无效。", 401, "UNAUTHORIZED")

    def rate_limit(self, key: str, maximum: int = 90) -> None:
        stamp = time.monotonic()
        with self.rate_lock:
            queue = self.rates.setdefault(key, collections.deque())
            while queue and queue[0] < stamp - 60:
                queue.popleft()
            if len(queue) >= maximum:
                raise AppError("请求过于频繁，请稍后再试。", 429, "RATE_LIMITED")
            queue.append(stamp)


def validate_identities(value) -> list[dict]:
    if not isinstance(value, list) or not 1 <= len(value) <= 20:
        raise AppError("身份配置需要 1–20 个账号。")
    users, tokens = set(), set()
    for item in value:
        if not isinstance(item, dict) or set(item) != {"id", "label", "token", "device_ids"}:
            raise AppError("身份配置结构无效。")
        identifier(item["id"])
        if not isinstance(item["label"], str) or not 1 <= len(item["label"]) <= 40:
            raise AppError("账号名称无效。")
        token = item["token"]
        if not isinstance(token, str) or not 32 <= len(token) <= 256 or not token.isascii() or any(c.isspace() for c in token):
            raise AppError("每个账号需要独立的至少 32 字符 ASCII Token。")
        if not isinstance(item["device_ids"], list) or len(item["device_ids"]) > 128:
            raise AppError("设备范围配置无效。")
        for device in item["device_ids"]:
            identifier(device)
        if item["id"] in users or token in tokens:
            raise AppError("账号与 Token 不得重复。")
        users.add(item["id"])
        tokens.add(token)
    return value


class PersonalizationHandler(BaseHTTPRequestHandler):
    server: PersonalizationServer
    protocol_version = "HTTP/1.0"

    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def log_message(self, *args):
        pass

    def _send(self, status: int, value, content_type="application/json; charset=utf-8"):
        data = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        for name, text in {
            "Content-Type": content_type, "Content-Length": str(len(data)), "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        }.items():
            self.send_header(name, text)
        self.end_headers()
        self.wfile.write(data)

    def _same_origin(self):
        port = self.server.server_port
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = self.headers.get("Host", "")
        if host not in allowed:
            raise AppError("当前服务仅接受本机访问。", 403, "INVALID_HOST")
        origin = self.headers.get("Origin")
        allowed_origins = {"http://" + h for h in allowed}
        public_origin = getattr(self.server, 'public_origin', '')
        if public_origin:
            allowed_origins.add(public_origin)
        if origin and origin not in allowed_origins:
            raise AppError("跨站请求被拒绝。", 403, "INVALID_ORIGIN")

    def _body(self) -> dict:
        if self.headers.get("Transfer-Encoding"):
            raise AppError("不支持分块请求。")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not lengths[0].isdigit():
            raise AppError("请求长度无效。")
        length = int(lengths[0])
        if length > 16384:
            raise AppError("请求过大。", 413, "BODY_TOO_LARGE")
        if length < 2 or self.headers.get_content_type() != "application/json":
            raise AppError("需要 JSON 请求。")
        try:
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError()
            value = json.loads(raw.decode("utf-8"))
            if not isinstance(value, dict):
                raise ValueError()
            return value
        except (ValueError, UnicodeError):
            raise AppError("JSON 请求无效。") from None

    def _handle(self):
        try:
            self._same_origin()
            self.server.rate_limit("ip:" + self.client_address[0], 600)
            parsed = urllib.parse.urlsplit(self.path)
            path, query = parsed.path, urllib.parse.parse_qs(parsed.query)
            if self.command == "GET" and path == "/health":
                return self._send(200, {"ok": True, "mode": self.server.app.mode, "planner": self.server.app.planner.name, "understanding": self.server.app.dialogue.understanding.name})
            if self.command == "GET" and path in ("/", "/personalization", "/insights", "/insights.html", "/app.js", "/graph.js", "/experience.js", "/cockpit.js", "/cockpit.css", "/network.js", "/floorplan.js", "/neural.js", "/development.js", "/style.css"):
                name = "index.html" if path in ("/", "/personalization", "/insights", "/insights.html") else path[1:]
                kind = "text/html; charset=utf-8" if name.endswith(".html") else "text/css; charset=utf-8" if name.endswith(".css") else "text/javascript; charset=utf-8"
                return self._send(200, (ASSETS / name).read_bytes(), kind)
            if self.command == "GET" and path == "/api/v1/preview-accounts" and self.server.preview:
                # These identities have no device permissions and are never accepted in execution mode.
                return self._send(200, {"accounts": self.server.identities, "notice": "仅本机虚拟住户，仅有虚拟设备范围。" if self.server.home else "仅本机体验账号，无设备权限。"})
            identity = self.server.authenticate(self.headers.get("Authorization", ""))
            self.server.rate_limit("user:" + identity["id"])
            app = self.server.app
            if self.command == "GET":
                if path == "/api/v1/home" and self.server.home:
                    return self._send(200, self.server.home.view(identity))
                if path == "/api/v1/development/jobs" and self.server.development:
                    return self._send(200, {"jobs": self.server.development.list(identity["id"])})
                if path == '/api/v1/development/readiness' and self.server.development:
                    return self._send(200, self.server.development.readiness())
                if path == "/api/v1/home/energy/template" and self.server.energy_workflow:
                    return self._send(200,self.server.energy_workflow.template(identity))
                if path.startswith("/api/v1/development/jobs/") and path.endswith("/activity") and self.server.development:
                    return self._send(200,self.server.development.activity(identity['id'],identifier(path.split('/')[-2])))
                if path.startswith('/api/v1/development/jobs/') and path.endswith('/workbench') and self.server.development:
                    return self._send(200, self.server.development.workbench(identity['id'], identifier(path.split('/')[-2])))
                if path == "/api/v1/me":
                    return self._send(200, {**identity, "mode": app.mode, "planner": app.planner.name, "understanding": app.dialogue.understanding.name,
                        "understanding_model": getattr(app.dialogue.understanding, "model", None)})
                if path == "/api/v1/memories":
                    return self._send(200, {"memories": app.memories(identity)})
                if path == "/api/v1/memory-graph":
                    source = query.get('source', ['current'])
                    if len(source) != 1 or source[0] not in ('current', 'simulated') or set(query) - {'source'}:
                        raise AppError('记忆来源选择无效。')
                    if source[0] == 'simulated':
                        if self.server.simulation_examples is None:
                            raise AppError('本实例尚未安装多场景模拟示例；没有替换当前住户的记录。', 503, 'EXAMPLES_UNAVAILABLE')
                        return self._send(200, self.server.simulation_examples)
                    return self._send(200, app.graph(identity))
                if path == "/api/v1/experiences":
                    return self._send(200, app.store.learning(identity["id"]))
                if path == "/api/v1/relationships":
                    return self._send(200, {"relationships": app.store.relationships(identity["id"])})
                if path == "/api/v1/tasks":
                    return self._send(200, app.store.task(identity["id"], identifier(query.get("request_id", [""])[0])))
                if path == "/api/v1/snapshot":
                    device = app.device(identity, query.get("device_id", [""])[0])
                    if not app.upstream:
                        raise AppError("本地预览没有连接设备。", 409, "PREVIEW_ONLY")
                    snapshot = app.upstream.snapshot(device)
                    fresh_snapshot(snapshot, device)
                    return self._send(200, snapshot)
            if path.startswith("/api/v1/memories/") and path.endswith("/aliases") and self.command in ("POST", "DELETE"):
                record_id = path.split("/")[-2]
                return self._send(200, app.change_alias(identity, record_id, self._body(), remove=self.command == "DELETE"))
            if self.command == "POST":
                body = self._body()
                if path == "/api/v1/home/plans" and self.server.device_workflow:
                    return self._send(202,self.server.device_workflow.plan(identity,body))
                if path == "/api/v1/home/energy/plans" and self.server.energy_workflow:
                    return self._send(200,self.server.energy_workflow.preview(identity,body))
                if path.startswith("/api/v1/home/energy/plans/") and path.endswith("/slots") and self.server.energy_workflow:
                    return self._send(202,self.server.energy_workflow.slot(identity,identifier(path.split('/')[-2]),body))
                if path == "/api/v1/development/jobs" and self.server.development:
                    return self._send(202, self.server.development.start(identity, body))
                if path.startswith("/api/v1/development/jobs/") and path.endswith("/revalidation") and self.server.development:
                    return self._send(200, self.server.development.revalidate(identity, identifier(path.split("/")[-2]), body))
                if path.startswith("/api/v1/development/jobs/") and path.endswith("/activation") and self.server.development:
                    return self._send(200, self.server.development.activate(identity, identifier(path.split("/")[-2]), body))
                if path == "/api/v1/requests":
                    task = self.server.device_workflow.natural(identity,body) if self.server.device_workflow else None
                    task = self.server.home_workflow.submit(identity, body) if task is None and self.server.home_workflow else task
                    task = task if task is not None else app.submit(identity, body)
                    return self._send(202 if task["status"].startswith("PENDING") else 200, task)
                if path == "/api/v1/authorizations":
                    if self.server.device_workflow:
                        task = self.server.device_workflow.authorize(identity,body)
                        if task is not None:return self._send(200,task)
                    if self.server.home_workflow:
                        task = self.server.home_workflow.authorize(identity, body)
                        if task is not None:
                            return self._send(200, task)
                    return self._send(200, app.authorize(identity, body))
                if path == "/api/v1/feedback":
                    return self._send(200, app.give_feedback(identity, body))
                if path == "/api/v1/corrections":
                    return self._send(200, app.correct_task(identity, body))
                if path == "/api/v1/relationships":
                    return self._send(200, app.propose_relationship(identity, body))
                with app.lock:
                    if path.startswith("/api/v1/experience-rules/") and path.endswith("/confirmation"):
                        return self._send(200, app.store.confirm_rule(identity["id"], identifier(path.split("/")[-2]), body))
                    if path.startswith("/api/v1/relationships/"):
                        relation_id = identifier(path.split("/")[-2])
                        if path.endswith("/confirmation"):
                            return self._send(200, app.store.consent_relationship(identity["id"], relation_id, body))
                        if path.endswith("/agreements"):
                            return self._send(200, app.store.propose_agreement(identity["id"], relation_id, body))
                    if path.startswith("/api/v1/agreements/") and path.endswith("/confirmation"):
                        return self._send(200, app.store.consent_agreement(identity["id"], identifier(path.split("/")[-2]), body))
            if self.command == "DELETE":
                with app.lock:
                    if path.startswith("/api/v1/experiences/"):
                        app.store.delete_episode(identity["id"], identifier(path.rsplit("/", 1)[1]))
                        return self._send(200, {"ok": True})
                    if path.startswith("/api/v1/relationships/"):
                        app.store.delete_relationship(identity["id"], identifier(path.rsplit("/", 1)[1]))
                        return self._send(200, {"ok": True})
            if path.startswith("/api/v1/memories/"):
                record_id = path.rsplit("/", 1)[1]
                if self.command == "DELETE":
                    app.delete_memory(identity, record_id)
                    return self._send(200, {"ok": True})
                if self.command == "PATCH":
                    return self._send(200, app.toggle_memory(identity, record_id, self._body()))
            raise AppError("接口不存在。", 404, "NOT_FOUND")
        except AppError as exc:
            self._send(exc.status, {"code": exc.code, "message": str(exc)})
        except (BrokenPipeError, ConnectionError, TimeoutError):
            pass
        except Exception:
            self._send(500, {"code": "INTERNAL_ERROR", "message": "服务暂时无法完成请求。"})

    do_GET = do_POST = do_DELETE = do_PATCH = _handle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="星居 AI 个性化应用（默认本机预览，无实体操作）")
    parser.add_argument("--port", type=int, default=8798)
    parser.add_argument("--planner", choices=("local_rules", "agentarts"), default="local_rules")
    parser.add_argument("--understanding", choices=("local_rules", "agentarts", "maas"), default="local_rules", help="对话理解；云端模式须显式配置，才会传送当前输入")
    parser.add_argument("--store", type=Path)
    parser.add_argument("--execute", action="store_true", help="显式连接正式 Product Agent；需身份配置和独立上游 Token")
    parser.add_argument("--virtual-home", action="store_true", help="独立本机虚拟家庭，软件状态与真实设备分离")
    parser.add_argument("--identities", type=Path)
    parser.add_argument("--public-origin", default="", help="虚拟家庭反向代理的明确 HTTPS 来源；仍只监听本机")
    parser.add_argument("--agent-base", default="http://127.0.0.1:8790")
    args = parser.parse_args(argv)
    lease = None
    try:
        if args.public_origin:
            origin = urllib.parse.urlsplit(args.public_origin)
            if not args.virtual_home or origin.scheme != 'https' or not origin.netloc or origin.username or origin.password or origin.path or origin.query or origin.fragment:
                raise AppError('公开来源只能是虚拟家庭的明确 HTTPS origin，不得含路径或用户信息。')
        preview = not args.execute
        local = ROOT / ".local" / "personalization"
        local.mkdir(parents=True, exist_ok=True)
        if args.virtual_home:
            if args.execute or args.identities:
                raise AppError("虚拟家庭不能同时连接正式执行配置。")
            path = local / "virtual-identities.json"
            if not path.exists():
                users = [{"id": "virtual-" + letter, "label": label + " · 虚拟住户", "token": secrets.token_urlsafe(32),
                          "device_ids": [d["device_id"] for d in DEVICES]}
                         for letter, label in (("a", "小川"), ("b", "小禾"), ("c", "阿远"))]
                path.write_text(json.dumps(users, ensure_ascii=False), encoding="utf-8")
            identities = json.loads(path.read_text(encoding="utf-8"))
            # This file is created solely for the explicit local virtual-home demo.
            for item in identities:item['device_ids']=[d['device_id'] for d in DEVICES]
            identities=validate_identities(identities)
            path.write_text(json.dumps(identities,ensure_ascii=False),encoding='utf-8')
            upstream = None
        elif preview:
            if args.identities:
                raise AppError("预览模式使用隔离体验账号，不读取真实身份配置。")
            path = local / "preview-identities.json"
            if not path.exists():
                users = [{"id": "demo-" + label.lower(), "label": "体验用户 " + label,
                          "token": secrets.token_urlsafe(32), "device_ids": []} for label in ("A", "B")]
                path.write_text(json.dumps(users, ensure_ascii=False), encoding="utf-8")
            identities = validate_identities(json.loads(path.read_text(encoding="utf-8")))
            if any(u.get("device_ids") for u in identities):
                raise AppError("预览账号不得包含设备权限。")
            upstream = None
        else:
            if not args.identities:
                raise AppError("执行模式需要 --identities 指向仓库外或 ignored .local 的身份配置。")
            resolved = args.identities.resolve()
            if args.identities.is_symlink():
                raise AppError("身份文件不能使用符号链接。")
            if resolved.is_relative_to(ROOT) and not resolved.is_relative_to(ROOT / ".local"):
                raise AppError("仓库内的真实身份文件只能保存在 ignored .local 中。")
            identities = validate_identities(json.loads(args.identities.read_text(encoding="utf-8")))
            if any(u.get("id", "").startswith("demo-") for u in identities):
                raise AppError("执行模式拒绝本地体验身份。")
            upstream = ProductAgent(args.agent_base, os.getenv("JBG_PERSONALIZATION_UPSTREAM_TOKEN", ""))
            if any(u.get("token") == upstream.token for u in identities):
                raise AppError("用户 Token 不得与上游 Token 相同。")
        planner = LocalPlanner() if args.planner == "local_rules" else AgentArtsPlanner.from_environment()
        understanding = {"local_rules": LocalUnderstanding, "agentarts": AgentArtsUnderstanding.from_environment,
                         "maas": MaaSUnderstanding.from_environment}[args.understanding]()
        if args.understanding == "maas":
            os.environ.pop("JBG_MAAS_API_KEY", None)  # keep only the client's process-memory copy
        store_path = args.store or local / ("virtual-home.sqlite" if args.virtual_home else "preview.sqlite" if preview else "live.sqlite")
        lease = StoreLease(store_path)
        store = MemoryStore(store_path)
        if args.virtual_home:
            upstream = VirtualHome(store)
        server = PersonalizationServer(("127.0.0.1", args.port), PersonalizationApp(store, planner, upstream, understanding), identities, preview)
        server.public_origin = args.public_origin
    except (AppError, ValueError, OSError) as exc:
        if lease is not None:
            lease.close()
        print("PERSONALIZATION_NOT_READY：配置不完整或本机资源不可用。" if not isinstance(exc, AppError) else str(exc), flush=True)
        return 1
    print(f"PERSONALIZATION_READY http://127.0.0.1:{server.server_port}/ mode={server.app.mode} planner={planner.name}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        lease.close()
    return 0
