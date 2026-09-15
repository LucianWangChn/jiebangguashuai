from __future__ import annotations

import json
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .config import GatewayConfig


class IoTDAError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, body: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.body = body


class IoTDAClient:
    def __init__(self, config: GatewayConfig) -> None:
        config.require_cloud_api()
        self.config = config
        self._token = ""
        self._token_expires_at = 0.0
        self._token_lock = threading.Lock()
        self._ssl_context = ssl.create_default_context()

    def get_device(self, device_id: str) -> dict[str, Any]:
        return self._request("GET", self._device_path(device_id))

    def get_shadow(self, device_id: str) -> dict[str, Any]:
        return self._request("GET", self._device_path(device_id) + "/shadow")

    def list_devices(self, product_id: str = "") -> list[dict[str, Any]]:
        query: dict[str, Any] = {"limit": 50}
        if product_id:
            query["product_id"] = product_id
        encoded = urllib.parse.urlencode(query)
        result = self._request(
            "GET", f"/v5/iot/{self.config.project_id}/devices?{encoded}"
        )
        return [item for item in result.get("devices", []) if isinstance(item, dict)]

    def create_device(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._request(
            "POST", f"/v5/iot/{self.config.project_id}/devices", body
        )

    def update_device(self, device_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", self._device_path(device_id), body)

    def delete_device(self, device_id: str) -> dict[str, Any]:
        return self._request("DELETE", self._device_path(device_id))

    def send_command(
        self,
        device_id: str,
        service_id: str,
        command_name: str,
        paras: dict[str, Any],
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            self._device_path(device_id) + "/commands",
            {"service_id": service_id, "command_name": command_name, "paras": dict(paras)},
            timeout=self.config.command_timeout_seconds,
        )

    def get_product(self, product_id: str) -> dict[str, Any]:
        quoted = urllib.parse.quote(product_id, safe="")
        return self._request("GET", f"/v5/iot/{self.config.project_id}/products/{quoted}")

    def update_product(self, product_id: str, body: dict[str, Any]) -> dict[str, Any]:
        quoted = urllib.parse.quote(product_id, safe="")
        return self._request("PUT", f"/v5/iot/{self.config.project_id}/products/{quoted}", body)

    def list_routing_rules(self) -> list[dict[str, Any]]:
        result = self._request(
            "GET", f"/v5/iot/{self.config.project_id}/routing-rule/rules?limit=50"
        )
        return [item for item in result.get("rules", []) if isinstance(item, dict)]

    def create_routing_rule(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._request(
            "POST", f"/v5/iot/{self.config.project_id}/routing-rule/rules", body
        )

    def list_rule_actions(self, rule_id: str) -> list[dict[str, Any]]:
        query = urllib.parse.urlencode({"rule_id": rule_id, "limit": 50})
        result = self._request(
            "GET", f"/v5/iot/{self.config.project_id}/routing-rule/actions?{query}"
        )
        return [item for item in result.get("actions", []) if isinstance(item, dict)]

    def create_rule_action(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._request(
            "POST", f"/v5/iot/{self.config.project_id}/routing-rule/actions", body
        )

    def change_rule_status(self, rule_id: str, active: bool) -> dict[str, Any]:
        quoted = urllib.parse.quote(rule_id, safe="")
        return self._request(
            "PUT",
            f"/v5/iot/{self.config.project_id}/routing-rule/rules/{quoted}",
            {"active": active},
        )

    def wait_for_shadow(
        self,
        device_id: str,
        service_id: str,
        expected: dict[str, Any],
        timeout: float | None = None,
        interval: float = 0.5,
    ) -> tuple[bool, dict[str, Any]]:
        deadline = time.monotonic() + (
            self.config.shadow_timeout_seconds if timeout is None else timeout
        )
        last: dict[str, Any] = {}
        while time.monotonic() <= deadline:
            last = reported_properties(self.get_shadow(device_id), service_id)
            if all(last.get(key) == value for key, value in expected.items()):
                return True, last
            time.sleep(interval)
        return False, last

    def _device_path(self, device_id: str) -> str:
        quoted = urllib.parse.quote(device_id, safe="")
        return f"/v5/iot/{self.config.project_id}/devices/{quoted}"

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        token = self._iam_token()
        headers = {
            "Content-Type": "application/json",
            "X-Auth-Token": token,
            "Instance-Id": self.config.instance_id,
        }
        data = None if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
        request = urllib.request.Request(
            self.config.endpoint + path,
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout, context=self._ssl_context) as response:
                content = response.read().decode("utf-8")
                return json.loads(content) if content else {}
        except urllib.error.HTTPError as exc:
            content = exc.read().decode("utf-8", errors="replace")
            raise IoTDAError(f"IoTDA HTTP {exc.code}: {content[:300]}", exc.code, content) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise IoTDAError(f"IoTDA request failed: {exc}") from exc

    def _iam_token(self) -> str:
        with self._token_lock:
            now = time.monotonic()
            if self._token and now < self._token_expires_at:
                return self._token
            body = {
                "auth": {
                    "identity": {
                        "methods": ["password"],
                        "password": {
                            "user": {
                                "name": self.config.iam_user,
                                "password": self.config.iam_password,
                                "domain": {"name": self.config.iam_domain},
                            }
                        },
                    },
                    "scope": {"project": {"id": self.config.project_id}},
                }
            }
            request = urllib.request.Request(
                self.config.iam_endpoint + "/v3/auth/tokens",
                data=json.dumps(body, separators=(",", ":")).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=30, context=self._ssl_context) as response:
                    token = response.headers.get("X-Subject-Token", "")
            except urllib.error.HTTPError as exc:
                content = exc.read().decode("utf-8", errors="replace")
                raise IoTDAError(f"IAM HTTP {exc.code}: {content[:300]}", exc.code, content) from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                raise IoTDAError(f"IAM request failed: {exc}") from exc
            if not token:
                raise IoTDAError("IAM response did not contain X-Subject-Token")
            self._token = token
            self._token_expires_at = now + 50 * 60
            return token


def reported_properties(shadow: dict[str, Any], service_id: str) -> dict[str, Any]:
    services: list[Any] = []
    for key in ("shadow", "device_shadow", "services"):
        value = shadow.get(key)
        if isinstance(value, list):
            services.extend(value)
        elif isinstance(value, dict):
            nested = value.get("services")
            if isinstance(nested, list):
                services.extend(nested)
    for service in services:
        if not isinstance(service, dict) or str(service.get("service_id", "")) != service_id:
            continue
        reported = service.get("reported")
        if isinstance(reported, dict):
            properties = reported.get("properties")
            return dict(properties if isinstance(properties, dict) else reported)
        properties = service.get("properties")
        if isinstance(properties, dict):
            return dict(properties)
    return {}
