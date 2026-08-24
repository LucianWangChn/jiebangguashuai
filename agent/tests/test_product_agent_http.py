from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any


AGENT_TOKEN = "agent-http-fixture-token"
GATEWAY_TOKEN = "fixture-sentinel-token"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def request_json(
    opener: urllib.request.OpenerDirector,
    method: str,
    url: str,
    *,
    token: str | None = None,
    payload: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    body = None
    headers: dict[str, str] = {"Accept": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with opener.open(request, timeout=5) as response:
            status = response.status
            content = response.read()
    except urllib.error.HTTPError as error:
        status = error.code
        content = error.read()
    return status, json.loads(content.decode("utf-8"))


def assert_true(value: bool, message: str) -> None:
    if not value:
        raise AssertionError(message)


def wait_fixture(ready_file: Path, process: subprocess.Popen[str]) -> dict[str, Any]:
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError(f"Gateway fixture exited early with {process.returncode}")
        try:
            text = ready_file.read_text(encoding="ascii")
            if text:
                return json.loads(text)
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        time.sleep(0.05)
    raise RuntimeError("Gateway fixture did not become ready")


def wait_agent(
    opener: urllib.request.OpenerDirector,
    base_url: str,
    process: subprocess.Popen[str],
) -> None:
    for _ in range(100):
        if process.poll() is not None:
            stdout, stderr = process.communicate(timeout=1)
            raise RuntimeError(
                f"Product Agent exited early with {process.returncode}: {stdout}\n{stderr}"
            )
        try:
            status, body = request_json(opener, "GET", f"{base_url}/health")
            if status == 200 and body.get("ok") is True:
                return
        except (OSError, ValueError):
            pass
        time.sleep(0.05)
    raise RuntimeError("Product Agent HTTP server did not become ready")


def stop_process(process: subprocess.Popen[str] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=3)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent-exe", required=True)
    parser.add_argument("--stdx-path", required=True)
    parser.add_argument("--fixture", default=str(Path(__file__).with_name("fixture_gateway.py")))
    args = parser.parse_args()

    agent_exe = Path(args.agent_exe).resolve()
    stdx_path = Path(args.stdx_path).resolve()
    fixture_script = Path(args.fixture).resolve()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    fixture_process: subprocess.Popen[str] | None = None
    agent_process: subprocess.Popen[str] | None = None

    with tempfile.TemporaryDirectory(prefix="jbg-agent-http-") as temp_dir:
        temp = Path(temp_dir)
        ready_file = temp / "fixture-ready.json"
        proxy_capture = temp / "proxy-capture.txt"
        try:
            fixture_process = subprocess.Popen(
                [
                    sys.executable,
                    str(fixture_script),
                    "--ready-file",
                    str(ready_file),
                    "--proxy-capture-file",
                    str(proxy_capture),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
            )
            fixture = wait_fixture(ready_file, fixture_process)
            gateway_base = f"http://127.0.0.1:{int(fixture['gateway_port'])}"
            agent_port = free_port()
            agent_base = f"http://127.0.0.1:{agent_port}"
            env = os.environ.copy()
            env["PATH"] = str(stdx_path) + os.pathsep + env.get("PATH", "")
            env["JBG_AGENT_API_TOKEN"] = AGENT_TOKEN
            env["GATEWAY_API_TOKEN"] = GATEWAY_TOKEN
            env["JBG_GATEWAY_BASE_URL"] = gateway_base
            agent_process = subprocess.Popen(
                [str(agent_exe), "--serve", "127.0.0.1", str(agent_port)],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
            )
            wait_agent(opener, agent_base, agent_process)

            def stats() -> int:
                status, body = request_json(opener, "GET", f"{gateway_base}/__test/stats")
                assert_true(status == 200, "fixture stats endpoint failed")
                return int(body["command_post_count"])

            baseline = stats()
            status, _ = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/requests",
                token="wrong-agent-token",
                payload={
                    "request_id": "bb-wrong-token",
                    "device_id": "room_node_01",
                    "principal": "harmony-user",
                    "text": "开灯",
                },
            )
            assert_true(status == 401, "wrong Agent token must return 401")
            assert_true(stats() == baseline, "wrong Agent token must not call Gateway command")

            status, body = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/requests",
                token=AGENT_TOKEN,
                payload={
                    "schema_version": "0.1-rc1",
                    "type": "command",
                    "request_id": "bb-raw-command",
                    "device_id": "room_node_01",
                    "command": "set_light",
                    "args": {"power": "ON"},
                },
            )
            assert_true(status == 400 and body.get("code") == "INVALID_REQUEST", "raw command must be rejected")
            assert_true(stats() == baseline, "raw command must not call Gateway command")

            status, body = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/requests",
                token=AGENT_TOKEN,
                payload={
                    "request_id": "bb-unsupported",
                    "device_id": "room_node_01",
                    "principal": "harmony-user",
                    "text": "打开空调",
                },
            )
            assert_true(status == 200 and body.get("status") == "NEEDS_INPUT", "unsupported action must not misroute")
            assert_true(stats() == baseline, "unsupported action must not call the lighting Gateway command")

            status, body = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/requests",
                token=AGENT_TOKEN,
                payload={
                    "request_id": "bb-negated",
                    "device_id": "room_node_01",
                    "principal": "harmony-user",
                    "text": "不要开灯",
                },
            )
            assert_true(status == 200 and body.get("status") == "NEEDS_INPUT", "negated action must fail closed")
            assert_true(stats() == baseline, "negated action must not call any Gateway command")

            status, body = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/requests",
                token=AGENT_TOKEN,
                payload={
                    "request_id": "bb-light-question",
                    "device_id": "room_node_01",
                    "principal": "harmony-user",
                    "text": "灯开了吗",
                },
            )
            assert_true(
                status == 200
                and body.get("status") == "SUCCESS"
                and body.get("snapshot", {}).get("profile") == "lighting",
                "lighting question must read a snapshot",
            )
            assert_true(stats() == baseline, "lighting question must not call any Gateway command")

            action = {
                "request_id": "bb-action-1",
                "device_id": "room_node_01",
                "principal": "harmony-user",
                "text": "开灯",
            }
            status, body = request_json(
                opener, "POST", f"{agent_base}/api/v1/requests", token=AGENT_TOKEN, payload=action
            )
            assert_true(status == 202 and body.get("status") == "PENDING_AUTHORIZATION", "action must wait")
            assert_true(stats() == baseline, "unapproved action must not call Gateway command")

            query = urllib.parse.urlencode({"request_id": action["request_id"]})
            status, body = request_json(
                opener, "GET", f"{agent_base}/api/v1/tasks?{query}", token=AGENT_TOKEN
            )
            assert_true(status == 200 and body.get("status") == "PENDING_AUTHORIZATION", "task must recover")

            status, _ = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/authorizations",
                token=AGENT_TOKEN,
                payload={"request_id": action["request_id"], "approved": True, "principal": "other-user"},
            )
            assert_true(status == 403, "principal mismatch must return 403")
            assert_true(stats() == baseline, "principal mismatch must not call Gateway command")

            denied_action = {
                "request_id": "bb-denied",
                "device_id": "room_node_01",
                "principal": "harmony-user",
                "text": "关灯",
            }
            status, _ = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/requests",
                token=AGENT_TOKEN,
                payload=denied_action,
            )
            assert_true(status == 202, "denied test action must enter pending")
            status, body = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/authorizations",
                token=AGENT_TOKEN,
                payload={"request_id": "bb-denied", "approved": False, "principal": "harmony-user"},
            )
            assert_true(status == 200 and body.get("status") == "DENIED", "denial must be recorded")
            assert_true(stats() == baseline, "denied action must not call Gateway command")

            status, body = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/authorizations",
                token=AGENT_TOKEN,
                payload={"request_id": action["request_id"], "approved": True, "principal": "harmony-user"},
            )
            assert_true(status == 200 and body.get("status") == "SUCCESS", "approved action must complete")
            after_approved = stats()
            assert_true(after_approved > baseline, "approved action must invoke Gateway command")

            status, body = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/authorizations",
                token=AGENT_TOKEN,
                payload={"request_id": action["request_id"], "approved": True, "principal": "harmony-user"},
            )
            assert_true(status == 200 and body.get("status") == "SUCCESS", "duplicate approval must be cached")
            assert_true(stats() == after_approved, "duplicate approval must not repeat command")

            status, body = request_json(
                opener, "POST", f"{agent_base}/api/v1/requests", token=AGENT_TOKEN, payload=action
            )
            assert_true(status == 200 and body.get("status") == "SUCCESS", "same request must return cache")
            assert_true(stats() == after_approved, "same request must not repeat command")

            conflict = dict(action)
            conflict["text"] = "关灯"
            status, body = request_json(
                opener, "POST", f"{agent_base}/api/v1/requests", token=AGENT_TOKEN, payload=conflict
            )
            assert_true(status == 409 and body.get("code") == "REQUEST_ID_CONFLICT", "conflict must be 409")
            assert_true(stats() == after_approved, "conflict must not repeat command")

            snapshot_query = urllib.parse.urlencode({"device_id": "room_node_01"})
            status, body = request_json(
                opener, "GET", f"{agent_base}/api/v1/snapshot?{snapshot_query}", token=AGENT_TOKEN
            )
            assert_true(
                status == 200
                and body.get("profile") == "lighting"
                and body.get("schema_version") == "0.1-rc1",
                "snapshot must expose profile and schema_version",
            )
            assert_true(stats() == after_approved, "snapshot read must not call Gateway command")

            read_request = {
                "request_id": "bb-read",
                "device_id": "room_node_01",
                "principal": "harmony-user",
                "text": "查看状态",
            }
            status, body = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/requests",
                token=AGENT_TOKEN,
                payload=read_request,
            )
            assert_true(status == 200 and body.get("status") == "SUCCESS", "read task must execute directly")
            assert_true(stats() == after_approved, "read task must not call Gateway command")

            concurrent_action = {
                "request_id": "bb-concurrent",
                "device_id": "room_node_01",
                "principal": "harmony-user",
                "text": "关灯",
            }
            status, _ = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/requests",
                token=AGENT_TOKEN,
                payload=concurrent_action,
            )
            assert_true(status == 202, "concurrent action must enter pending")
            before_concurrent = stats()

            def approve_concurrently(_: int) -> tuple[int, dict[str, Any]]:
                worker_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                return request_json(
                    worker_opener,
                    "POST",
                    f"{agent_base}/api/v1/authorizations",
                    token=AGENT_TOKEN,
                    payload={
                        "request_id": "bb-concurrent",
                        "approved": True,
                        "principal": "harmony-user",
                    },
                )

            with ThreadPoolExecutor(max_workers=6) as pool:
                concurrent_results = list(pool.map(approve_concurrently, range(6)))
            assert_true(
                all(status_code in {200, 202} for status_code, _ in concurrent_results),
                "concurrent duplicate authorization returned an unexpected status",
            )
            concurrent_query = urllib.parse.urlencode({"request_id": "bb-concurrent"})
            status, body = request_json(
                opener, "GET", f"{agent_base}/api/v1/tasks?{concurrent_query}", token=AGENT_TOKEN
            )
            assert_true(status == 200 and body.get("status") == "SUCCESS", "concurrent task must complete")
            after_concurrent = stats()
            assert_true(
                after_concurrent == before_concurrent + 1,
                "concurrent duplicate authorization executed the command more than once",
            )

            status, _ = request_json(opener, "GET", f"{gateway_base}/__test/fail-state-after/2")
            assert_true(status == 200, "failed to arm final-readback failure")
            uncertain_action = {
                "request_id": "bb-unknown",
                "device_id": "room_node_01",
                "principal": "harmony-user",
                "text": "关灯",
            }
            status, _ = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/requests",
                token=AGENT_TOKEN,
                payload=uncertain_action,
            )
            assert_true(status == 202, "uncertain action must enter pending")
            status, body = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/authorizations",
                token=AGENT_TOKEN,
                payload={"request_id": "bb-unknown", "approved": True, "principal": "harmony-user"},
            )
            assert_true(status == 200 and body.get("status") == "UNKNOWN", "failed readback must remain UNKNOWN")

            mode_action = {
                "request_id": "bb-mode-auto",
                "device_id": "room_node_01",
                "principal": "harmony-user",
                "text": "将灯光控制模式切换为 AUTO",
            }
            status, body = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/requests",
                token=AGENT_TOKEN,
                payload=mode_action,
            )
            assert_true(
                status == 202 and body.get("status") == "PENDING_AUTHORIZATION",
                "mode action must wait for authorization",
            )
            before_mode = stats()
            status, body = request_json(
                opener,
                "POST",
                f"{agent_base}/api/v1/authorizations",
                token=AGENT_TOKEN,
                payload={"request_id": "bb-mode-auto", "approved": True, "principal": "harmony-user"},
            )
            mode_snapshot = body.get("snapshot", {}).get("snapshot", {})
            assert_true(
                status == 200
                and body.get("status") == "SUCCESS"
                and mode_snapshot.get("device", {}).get("control_mode") == "AUTO",
                "Harmony mode text must complete Planner/Tool/readback",
            )
            assert_true(stats() == before_mode + 1, "mode action must issue exactly one Gateway command")

            assert_true(not proxy_capture.exists() or not proxy_capture.read_text(encoding="ascii"),
                        "localhost Product Agent traffic reached configured proxy")
            print("PRODUCT_AGENT_HTTP_BLACKBOX_OK")
            return 0
        finally:
            stop_process(agent_process)
            stop_process(fixture_process)


if __name__ == "__main__":
    raise SystemExit(main())
