"""Run terminal channels against a real Cangjie process and real SQLite API.

Only the device runtime/executor is a software fixture. No cloud, serial port,
vehicle, watch, or Harmony device is contacted. This is E1 software evidence.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request


ROOT = Path(__file__).resolve().parents[2]
GATEWAY_TOKEN = "fixture-sentinel-token"
TABLET_TOKEN = "software-tablet-fixture-credential"
PHONE_TOKEN = "software-phone-fixture-credential"
OTHER_TOKEN = "software-other-fixture-credential"
LEGACY_TOKEN = "software-legacy-fixture-credential"
OWNER = "software-owner"


def clean_environment() -> dict[str, str]:
    # Never propagate cloud, Wi-Fi, CodeArts, or operator service credentials.
    names = ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA")
    result = {name: os.environ[name] for name in names if name in os.environ}
    result["PYTHONIOENCODING"] = "utf-8"
    result["PYTHONDONTWRITEBYTECODE"] = "1"
    return result


def stop(process: subprocess.Popen[str] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=3)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-exe", required=True)
    parser.add_argument("--stdx-path", required=True)
    parser.add_argument("--runtime-path", action="append", default=[])
    args = parser.parse_args()
    executable = str(Path(args.agent_exe).resolve())
    gateway: subprocess.Popen[str] | None = None
    agent: subprocess.Popen[str] | None = None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    passed: list[str] = []

    with tempfile.TemporaryDirectory(prefix="xingspace-cross-client-") as directory:
        database = Path(directory) / "service-records.sqlite3"
        try:
            ready = Path(directory) / "gateway-ready.json"

            def start_gateway() -> tuple[subprocess.Popen[str], int]:
                ready.unlink(missing_ok=True)
                process = subprocess.Popen([
                    sys.executable, str(ROOT / "agent/tests/fixture_service_gateway.py"),
                    "--database", str(database), "--ready-file", str(ready),
                ], env=clean_environment(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True, encoding="utf-8")
                for _ in range(100):
                    if process.poll() is not None:
                        stdout, stderr = process.communicate(timeout=1)
                        raise AssertionError(f"software Gateway fixture exited: {stdout}\n{stderr}")
                    try:
                        info = json.loads(ready.read_text(encoding="utf-8"))
                        return process, info["gateway_port"]
                    except (FileNotFoundError, ValueError):
                        time.sleep(0.05)
                stop(process)
                raise AssertionError("software Gateway fixture did not become ready")

            gateway, gateway_port = start_gateway()
            port = free_port()
            base = f"http://127.0.0.1:{port}"
            environment = clean_environment()
            environment["PATH"] = os.pathsep.join([str(Path(args.stdx_path).resolve()),
                                                    *(str(Path(item).resolve()) for item in args.runtime_path),
                                                    environment.get("PATH", "")])
            environment.update({
                "JBG_AGENT_API_TOKEN": LEGACY_TOKEN, "GATEWAY_API_TOKEN": GATEWAY_TOKEN,
                "JBG_GATEWAY_BASE_URL": f"http://127.0.0.1:{gateway_port}",
                "JBG_AGENT_CLIENTS_JSON": json.dumps([
                    {"token": TABLET_TOKEN, "principal": OWNER, "client_id": "software-tablet"},
                    {"token": PHONE_TOKEN, "principal": OWNER, "client_id": "software-phone"},
                    {"token": OTHER_TOKEN, "principal": "software-other", "client_id": "software-other"},
                ]),
            })

            def start_agent() -> subprocess.Popen[str]:
                process = subprocess.Popen([executable, "--serve", "127.0.0.1", str(port)], env=environment,
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
                for _ in range(100):
                    if process.poll() is not None:
                        stdout, stderr = process.communicate(timeout=1)
                        raise AssertionError(f"Cangjie exited code={process.returncode}: {stdout}\n{stderr}")
                    try:
                        with opener.open(base + "/health", timeout=1) as response:
                            if response.status == 200:
                                return process
                    except (OSError, urllib.error.URLError):
                        pass
                    time.sleep(0.05)
                stop(process)
                raise AssertionError("Cangjie service did not become ready")

            agent = start_agent()

            def stats() -> dict[str, object]:
                request = urllib.request.Request(environment["JBG_GATEWAY_BASE_URL"] + "/__test/stats",
                                                 headers={"Authorization": "Bearer " + GATEWAY_TOKEN})
                with opener.open(request, timeout=3) as response:
                    return json.loads(response.read().decode("utf-8"))

            def command_count() -> int:
                return stats()["command_execution_count"]

            def raw_json(method: str, url: str, token: str, body: dict[str, object] | None = None) -> tuple[int, dict[str, object]]:
                data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
                request = urllib.request.Request(url, data=data, method=method, headers={
                    "Authorization": "Bearer " + token, "Content-Type": "application/json",
                })
                try:
                    response = opener.open(request, timeout=10)
                except urllib.error.HTTPError as error:
                    response = error
                with response:
                    return response.status, json.loads(response.read().decode("utf-8"))

            def invoke(token: str, command: list[str], *, principal: str = OWNER,
                       expected: tuple[int, ...] = (200, 201, 202)) -> dict[str, object]:
                cli_environment = clean_environment()
                cli_environment["SOFTWARE_TEST_CLIENT_TOKEN"] = token
                result = subprocess.run([
                    sys.executable, str(ROOT / "tools/service_client.py"), "--base-url", base,
                    "--principal", principal, "--token-env", "SOFTWARE_TEST_CLIENT_TOKEN", *command,
                ], env=cli_environment, capture_output=True, text=True, encoding="utf-8", timeout=20)
                try:
                    output = json.loads(result.stdout)
                except ValueError as error:
                    raise AssertionError(f"invalid CLI output: {result.stdout}\n{result.stderr}") from error
                assert output.get("evidence") == "SOFTWARE_CLIENT_ONLY", output
                assert output.get("http_status") in expected, output
                assert result.returncode == (0 if output["http_status"] < 300 else 1), output
                for credential in (TABLET_TOKEN, PHONE_TOKEN, OTHER_TOKEN, LEGACY_TOKEN, GATEWAY_TOKEN):
                    assert credential not in result.stdout + result.stderr, "credential leaked in CLI output"
                return output["response"]

            def create(service_id: str, *extra: str) -> dict[str, object]:
                return invoke(TABLET_TOKEN, ["create", "--service-id", service_id,
                                            "--step", "remote", "room_node_01", "将灯光控制模式切换为 REMOTE",
                                            "--step", "light", "room_node_01", "开灯", *extra])

            def action(record: dict[str, object], action_id: str, action_name: str = "APPROVE", **options: object) -> dict[str, object]:
                return invoke(PHONE_TOKEN, ["act", "--service-id", record["service_id"], "--action-id", action_id,
                                           "--plan-revision", str(record["plan_revision"]), "--nonce", record["nonce"],
                                           "--action", action_name], **options)

            record = create("cross-client-success", "--confirmation-ttl-seconds", "5")
            recovered = invoke(PHONE_TOKEN, ["get", "--service-id", "cross-client-success"])
            assert recovered == record, "separate client credentials did not read the same plan"
            assert command_count() == 0, "creation or read executed a device action"
            passed.append("tablet_create_phone_read_same_plan")
            invoke(OTHER_TOKEN, ["get", "--service-id", "cross-client-success"], expected=(403,))
            invoke(OTHER_TOKEN, ["get", "--service-id", "cross-client-success"],
                   principal="software-other", expected=(403, 404))
            invoke(LEGACY_TOKEN, ["get", "--service-id", "cross-client-success"], expected=(401,))
            passed.append("principal_forgery_and_legacy_credential_rejected")
            wrong = dict(record, nonce="wrong-confirmation-nonce")
            action(wrong, "wrong-nonce", expected=(403, 409))
            wrong = dict(record, plan_revision=record["plan_revision"] + 1)
            action(wrong, "wrong-revision", expected=(409,))
            assert command_count() == 0, "invalid confirmation called the device executor"
            passed.append("nonce_and_plan_revision_guard")
            result = action(record, "phone-approve")
            assert result["status"] == "SUCCESS", result
            assert result["last_client_id"] == "software-phone" and isinstance(result["last_action_at"], int), result
            count = command_count()
            assert count == 2, "each ordered step must execute once"
            assert action(record, "phone-approve") == result, "exact repeated action changed the result"
            assert command_count() == count
            action(record, "phone-approve", "DENY", expected=(409,))
            assert command_count() == count, "conflicting action content repeated execution"
            before_restart = stats()
            passed.append("cross_client_confirm_and_exact_retry_no_duplicate")

            stop(agent)
            agent = None
            stop(gateway)
            gateway = None
            gateway, gateway_port = start_gateway()
            environment["JBG_GATEWAY_BASE_URL"] = f"http://127.0.0.1:{gateway_port}"
            agent = start_agent()
            deadline = record["confirmation_expires_at"] + 1
            while time.time() < deadline:
                time.sleep(max(0.001, min(0.1, deadline - time.time())))
            assert invoke(TABLET_TOKEN, ["get", "--service-id", "cross-client-success"]) == result
            assert action(record, "phone-approve") == result
            assert stats() == before_restart, "restart or expired-ticket replay repeated command submission"
            passed.append("both_process_restart_and_expired_ticket_exact_replay")

            expired = create("cross-client-expired", "--confirmation-ttl-seconds", "1")
            while time.time() <= expired["confirmation_expires_at"]:
                time.sleep(0.05)
            action(expired, "expired-approve", expected=(409, 410))
            assert command_count() == count, "expired approval executed a command"
            passed.append("expired_unconfirmed_plan_never_executes")

            denied = create("cross-client-denied")
            assert action(denied, "deny-service", "DENY")["status"] == "DENIED"
            action(denied, "approve-denied", expected=(409,))
            assert command_count() == count, "denied service executed a command"
            passed.append("cross_client_denial_never_executes")

            future = int(time.time()) + 3
            deferred = create("cross-client-deferred", "--execute-after", str(future),
                              "--execute-before", str(future + 120), "--confirmation-ttl-seconds", "1")
            confirmed = action(deferred, "approve-future")
            assert confirmed["status"] == "CONFIRMED", confirmed
            assert command_count() == count, "future plan executed before its window"
            while time.time() < future:
                time.sleep(0.05)
            assert command_count() == count, "this milestone must not imply a background scheduler"
            assert time.time() > deferred["confirmation_expires_at"], "approved ticket should expire before execution"
            executed = action(deferred, "execute-future", "EXECUTE")
            assert executed["status"] == "SUCCESS", executed
            assert count + 1 <= command_count() <= count + 2
            assert all(step["status"] == "SUCCESS" for step in executed["steps"])
            passed.append("saved_confirmation_then_explicit_window_execution")

            # These pairs collided with naive service_id + '_' + step_id IDs.
            for service_id, step_id, text in (("a_b", "c", "关灯"), ("a", "b_c", "开灯")):
                collision_plan = invoke(TABLET_TOKEN, ["create", "--service-id", service_id,
                                                      "--step", step_id, "room_node_01", text])
                collision_result = action(collision_plan, "approve-" + service_id)
                assert collision_result["status"] == "SUCCESS", collision_result
                assert collision_result["steps"][0]["result"]["status"] == "SUCCESS", collision_result
            passed.append("service_step_identifiers_do_not_share_child_task")

            interrupted = create("cross-client-interrupted")
            records_url = environment["JBG_GATEWAY_BASE_URL"] + "/v1/service-records"
            query = "?service_id=cross-client-interrupted&principal=" + OWNER
            status, stored = raw_json("GET", records_url + query, GATEWAY_TOKEN)
            assert status == 200, stored
            snapshot = stored["snapshot"]
            snapshot["status"] = "RUNNING"
            # Deterministically seed the durable execution fence. This does not
            # claim a real crash during a hardware command was exercised.
            status, seeded = raw_json("POST", records_url, GATEWAY_TOKEN, {
                "service_id": interrupted["service_id"], "principal": OWNER,
                "expected_version": stored["version"], "snapshot": snapshot,
                "events": [{"event_id": "software-interrupted-fence"}], "actions": [],
            })
            assert status == 200, seeded
            before_recovery = stats()
            stop(agent)
            agent = start_agent()
            retried_create = create("cross-client-interrupted")
            assert retried_create["status"] == "UNKNOWN", retried_create
            assert stats() == before_recovery, "creation retry replayed interrupted execution"
            passed.append("creation_retry_recovers_interrupted_fence_without_execution")
            recovered_unknown = invoke(PHONE_TOKEN, ["get", "--service-id", interrupted["service_id"]])
            assert recovered_unknown["status"] == "UNKNOWN", recovered_unknown
            assert all(step["status"] == "PENDING" for step in recovered_unknown["steps"])
            action(recovered_unknown, "do-not-replay", "EXECUTE", expected=(409,))
            assert stats() == before_recovery, "UNKNOWN recovery reissued a device command"
            passed.append("seeded_interrupted_RUNNING_recovers_UNKNOWN_without_replay")

            final_command_count = command_count()
            stop(gateway)
            gateway = None
            unavailable_body = {"service_id": "backend-unavailable", "principal": OWNER,
                                "steps": [{"step_id": "light", "device_id": "room_node_01", "text": "关灯"}]}
            status, failure = raw_json("POST", base + "/api/v1/services", TABLET_TOKEN, unavailable_body)
            assert status == 503 and failure["code"] == "SERVICE_STORE_UNAVAILABLE", failure
            cli_environment = clean_environment()
            cli_environment["SOFTWARE_TEST_CLIENT_TOKEN"] = TABLET_TOKEN
            uncertain = subprocess.run([
                sys.executable, str(ROOT / "tools/service_client.py"), "--base-url", base,
                "--principal", OWNER, "--token-env", "SOFTWARE_TEST_CLIENT_TOKEN", "create",
                "--service-id", "backend-unavailable", "--step", "light", "room_node_01", "关灯",
            ], env=cli_environment, capture_output=True, text=True, encoding="utf-8", timeout=20)
            uncertain_output = json.loads(uncertain.stdout)
            assert uncertain.returncode == 2 and uncertain_output["code"] == "POST_RESULT_UNCERTAIN", uncertain_output
            assert uncertain_output["uncertain"] is True
            passed.append("backend_503_and_client_conservative_POST_uncertainty")

            print(json.dumps({"status": "PASS", "evidence_level": "E1", "checks": passed,
                              "real_cangjie_process": True, "real_gateway_http_and_sqlite": True,
                              "software_device_fixture": True, "cloud_or_physical_calls": False,
                              "gateway_command_count_after_restart": final_command_count,
                              "interruption_fixture": "seeded_durable_RUNNING_fence"}, ensure_ascii=False, indent=2))
            return 0
        finally:
            stop(agent)
            stop(gateway)


if __name__ == "__main__":
    raise SystemExit(main())
