from __future__ import annotations

import contextlib
import io
import json
import os
import socket
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from tools.service_client import ClientError, ServiceClient, main


TOKEN = "software-client-fixture-token"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_: object) -> None:
        pass

    def do_GET(self) -> None:
        self.respond()

    def do_POST(self) -> None:
        self.respond()

    def respond(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.server.calls.append((self.command, self.path, self.headers, body))  # type: ignore[attr-defined]
        mode = self.server.mode  # type: ignore[attr-defined]
        if mode == "drop":
            self.connection.shutdown(socket.SHUT_RDWR)
            self.connection.close()
            return
        if mode == "redirect":
            self.send_response(307)
            self.send_header("Location", "/credential-capture")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        status = 503 if mode == "server-error" else 403 if mode == "forbidden" else 200
        response: object = {"service_id": "service-1", "principal": "member", "plan_revision": 1,
                            "version": 1, "nonce": "reviewed-nonce", "status": "PENDING_CONFIRMATION"}
        if mode == "forbidden":
            response = {"ok": False, "code": "PRINCIPAL_MISMATCH", "message": "not authorized"}
        elif mode == "wrong-identity":
            response = {"service_id": "another-service", "principal": "member"}
        elif mode == "echo-token":
            response["detail"] = self.headers.get("Authorization")
        content = b"not json" if mode == "invalid-json" else json.dumps(response).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


class ServiceClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.server.daemon_threads = True
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def setUp(self) -> None:
        self.server.calls = []
        self.server.mode = "normal"
        self.client = ServiceClient(self.base, "member", TOKEN)

    def test_client_sends_only_frozen_agent_fields(self) -> None:
        self.client.create("service-1", [{"step_id": "light", "device_id": "room_node_01", "text": "关灯"}],
                           confirmation_ttl_seconds=30, execute_after=12, execute_before=40)
        method, path, headers, body = self.server.calls[0]
        self.assertEqual((method, path), ("POST", "/api/v1/services"))
        self.assertEqual(headers["Authorization"], "Bearer " + TOKEN)
        self.assertEqual(json.loads(body), {
            "service_id": "service-1", "principal": "member",
            "steps": [{"step_id": "light", "device_id": "room_node_01", "text": "关灯"}],
            "confirmation_ttl_seconds": 30, "execute_after": 12, "execute_before": 40,
        })
        self.client.get("service-1")
        self.assertEqual(self.server.calls[1][1], "/api/v1/services?service_id=service-1&principal=member")

    def test_action_reuses_exact_reviewed_identity(self) -> None:
        self.client.act("service-1", action_id="decision-1", plan_revision=1,
                        nonce="reviewed-nonce", action="APPROVE")
        method, path, _, body = self.server.calls[0]
        self.assertEqual((method, path), ("POST", "/api/v1/service-actions"))
        self.assertEqual(json.loads(body), {
            "service_id": "service-1", "principal": "member", "action_id": "decision-1",
            "plan_revision": 1, "nonce": "reviewed-nonce", "action": "APPROVE",
        })

    def test_redirect_is_not_followed_and_post_is_uncertain(self) -> None:
        self.server.mode = "redirect"
        with self.assertRaises(ClientError) as raised:
            self.client.act("service-1", action_id="decision-1", plan_revision=1, nonce="nonce", action="APPROVE")
        self.assertTrue(raised.exception.uncertain)
        self.assertEqual(len(self.server.calls), 1)
        self.assertNotIn(TOKEN, str(raised.exception))

    def test_post_500_and_dropped_connection_are_not_retried(self) -> None:
        for mode in ("server-error", "drop"):
            with self.subTest(mode=mode):
                self.server.mode = mode
                count = len(self.server.calls)
                with self.assertRaises(ClientError) as raised:
                    self.client.create("service-1", [{"step_id": "a", "device_id": "room", "text": "开灯"}])
                self.assertEqual(raised.exception.code, "POST_RESULT_UNCERTAIN")
                self.assertEqual(len(self.server.calls), count + 1)

    def test_malformed_or_wrong_identity_post_response_is_uncertain(self) -> None:
        for mode in ("invalid-json", "wrong-identity"):
            with self.subTest(mode=mode):
                self.server.mode = mode
                with self.assertRaises(ClientError) as raised:
                    self.client.act("service-1", action_id="decision-1", plan_revision=1, nonce="nonce", action="DENY")
                self.assertTrue(raised.exception.uncertain)

    def test_get_failure_does_not_report_action_uncertainty(self) -> None:
        self.server.mode = "invalid-json"
        with self.assertRaises(ClientError) as raised:
            self.client.get("service-1")
        self.assertEqual(raised.exception.code, "READ_FAILED")
        self.assertFalse(raised.exception.uncertain)

    def test_4xx_is_returned_as_definite_server_rejection(self) -> None:
        self.server.mode = "forbidden"
        response = self.client.get("service-1")
        self.assertEqual(response.status, 403)
        self.assertEqual(response.body["code"], "PRINCIPAL_MISMATCH")

    def test_credential_environment_missing_fails_before_network(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ClientError):
                ServiceClient.from_environment(self.base, "member", "TABLET_SERVICE_TOKEN")
        self.assertEqual(len(self.server.calls), 0)

    def test_remote_http_and_embedded_credentials_are_rejected(self) -> None:
        for url in ("http://192.168.1.12:8790", "https://user:pass@example.test", "https://example.test/?key=value",
                    "https://example.test/#fragment", "https://example.test/api", "http://127.0.0.1:0"):
            with self.subTest(url=url), self.assertRaises(ClientError):
                ServiceClient(url, "member", TOKEN)
        self.assertEqual(len(self.server.calls), 0)

    def test_invalid_ids_duplicate_steps_and_nonfinite_timeout_fail_locally(self) -> None:
        for service_id in ("", "bad id", "id:invalid", "x" * 41, "_leading", "-leading"):
            with self.subTest(service_id=service_id), self.assertRaises(ClientError):
                self.client.get(service_id)
        with self.assertRaises(ClientError):
            self.client.create("service-1", [{"step_id": "a", "device_id": "room", "text": "开灯"}] * 2)
        with self.assertRaises(ClientError):
            ServiceClient(self.base, "member", TOKEN, timeout=float("nan"))
        self.assertEqual(len(self.server.calls), 0)

    def test_cli_reads_named_credential_and_redacts_untrusted_echo(self) -> None:
        self.server.mode = "echo-token"
        token = 'fixture-quote-"-and-backslash-\\-token'
        output = io.StringIO()
        with patch.dict(os.environ, {"PHONE_SERVICE_TOKEN": token}), contextlib.redirect_stdout(output):
            code = main(["--base-url", self.base, "--principal", "member", "--token-env", "PHONE_SERVICE_TOKEN",
                         "get", "--service-id", "service-1"])
        self.assertEqual(code, 0)
        body = json.loads(output.getvalue())
        self.assertEqual(body["evidence"], "SOFTWARE_CLIENT_ONLY")
        self.assertEqual(body["response"]["detail"], "Bearer [REDACTED]")
        self.assertNotIn(token, output.getvalue())


if __name__ == "__main__":
    unittest.main()
