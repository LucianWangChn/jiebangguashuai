from __future__ import annotations

import http.client
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import urlencode

from iot_gateway.api import GatewayApiServer
from iot_gateway.service_records import MAX_REQUEST_BYTES, ServiceRecordStore
from test_service_records import _body


@contextmanager
def _server(store, token="test-internal-token"):
    runtime = SimpleNamespace(control_owner="agent", public_status=lambda: {"control_owner": "agent"})
    executor = Mock()
    server = GatewayApiServer(runtime, executor, port=0, bearer_token=token, service_record_store=store)
    server.start()
    try:
        yield server, executor
    finally:
        server.stop()


def _request(server, method, path="/v1/service-records", body=None, token="test-internal-token", headers=None):
    connection = http.client.HTTPConnection(*server.address, timeout=3)
    request_headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    request_headers.update(headers or {})
    data = json.dumps(body) if body is not None and not isinstance(body, str) else body
    try:
        connection.request(method, path, data, request_headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


class ServiceRecordApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "records.sqlite3"
        self.store = ServiceRecordStore(self.path)

    def test_http_commit_and_recovery_after_server_restart(self):
        with _server(self.store) as (server, executor):
            status, saved = _request(server, "POST", body=_body())
            self.assertEqual(status, 200)
            executor.execute.assert_not_called()
        with _server(ServiceRecordStore(self.path)) as (server, executor):
            query = urlencode({"service_id": "tasks:owner-1", "principal": "owner-1"})
            status, loaded = _request(server, "GET", f"/v1/service-records?{query}")
            self.assertEqual((status, loaded), (200, saved))
            executor.execute.assert_not_called()

    def test_authentication_is_required_before_any_record_access(self):
        with _server(self.store) as (server, _):
            for method in ("GET", "POST"):
                with self.subTest(method=method):
                    status, _ = _request(server, method, body=_body() if method == "POST" else None, token="wrong")
                    self.assertEqual(status, 401)

    def test_store_is_explicit_and_empty_token_disables_new_interface(self):
        for store, token in ((None, "test-internal-token"), (self.store, "")):
            with _server(store, token) as (server, _):
                status, result = _request(server, "POST", body=_body(), token=token)
                self.assertEqual(status, 503)
                self.assertEqual(result["code"], "SERVICE_STORE_UNAVAILABLE")
                self.assertEqual(_request(server, "GET", "/health", token=token)[0], 200)

    def test_cross_principal_cannot_read_or_modify(self):
        self.store.commit(_body())
        with _server(self.store) as (server, executor):
            status, body = _request(server, "GET", "/v1/service-records?service_id=tasks%3Aowner-1&principal=owner-2")
            self.assertEqual((status, body["code"]), (404, "SERVICE_RECORD_NOT_FOUND"))
            status, body = _request(server, "POST", body=_body(1, principal="owner-2"))
            self.assertEqual((status, body["code"]), (404, "SERVICE_RECORD_NOT_FOUND"))
            executor.execute.assert_not_called()

    def test_conflicting_cas_and_receipts_return_machine_code(self):
        self.store.commit(_body())
        with _server(self.store) as (server, _):
            for body in (_body(), _body(1, actions=[{"action_id": "action-1"}])):
                with self.subTest(body=body):
                    status, result = _request(server, "POST", body=body)
                    self.assertEqual((status, result["code"]), (409, "SERVICE_RECORD_CONFLICT"))

    def test_malformed_fields_queries_json_and_limits_return_400(self):
        with _server(self.store) as (server, _):
            for query in ("", "?service_id=a", "?service_id=a&principal=b&principal=c", "?service_id=a&principal=b&extra=c"):
                with self.subTest(query=query):
                    status, body = _request(server, "GET", "/v1/service-records" + query)
                    self.assertEqual((status, body["code"]), (400, "SERVICE_RECORD_INVALID"))
            for body in ("{invalid", "[]", '{"snapshot":{},"snapshot":{}}', _body(extra=1), _body(expected_version=False)):
                with self.subTest(body=body):
                    self.assertEqual(_request(server, "POST", body=body)[0], 400)
            self.assertEqual(_request(server, "POST", body="{}", headers={"Content-Length": str(MAX_REQUEST_BYTES + 1)})[0], 400)
            self.assertEqual(_request(server, "POST", body="{}", headers={"Content-Type": "text/plain"})[0], 400)
            self.assertEqual(_request(server, "POST", "/v1/service-records?principal=bad", _body())[0], 400)

    def test_database_failure_does_not_expose_details(self):
        with _server(self.store) as (server, _):
            with patch.object(self.store, "commit", side_effect=sqlite3.OperationalError("private host path")):
                status, result = _request(server, "POST", body=_body())
            self.assertEqual((status, result["code"]), (503, "SERVICE_STORE_UNAVAILABLE"))
            self.assertNotIn("private", json.dumps(result))

    def test_non_loopback_bind_rejected_when_store_injected(self):
        with self.assertRaisesRegex(ValueError, "loopback"):
            GatewayApiServer(Mock(), Mock(), host="0.0.0.0", port=0, service_record_store=self.store)

    def test_shutdown_fence_prevents_commit(self):
        with _server(self.store) as (server, _):
            server._command_admission.close()
            status, result = _request(server, "POST", body=_body())
            self.assertEqual((status, result["code"]), (503, "SERVICE_STORE_UNAVAILABLE"))
            with closing(sqlite3.connect(self.path)) as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM service_records").fetchone()[0], 0)
