from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from .domain import AppError
from .planner import _NoRedirect


class ProductAgent:
    """No cloud/Gateway credentials; only the existing formal four-interface boundary."""

    def __init__(self, base_url: str, token: str) -> None:
        url = urllib.parse.urlsplit(base_url)
        if url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost") or url.username or url.password or url.path not in ("", "/") or url.query or url.fragment:
            raise AppError("Product Agent 上游必须是本机 HTTP 服务。")
        if not token or "\r" in token or "\n" in token:
            raise AppError("Product Agent Token 缺失或无效。")
        self.base_url, self.token = base_url.rstrip("/"), token
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        request = urllib.request.Request(self.base_url + path,
            data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None,
            headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json"}, method=method)
        try:
            with self.opener.open(request, timeout=20) as response:
                raw = response.read(131073)
            if len(raw) > 131072:
                raise ValueError("response limit")
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError("response shape")
            return value
        except Exception:
            raise AppError("上游结果暂时无法确认；不自动重发。", 502, "UPSTREAM_UNKNOWN") from None

    def snapshot(self, device_id: str) -> dict:
        return self.call("GET", "/api/v1/snapshot?device_id=" + urllib.parse.quote(device_id, safe=""))

    def execute(self, request_id: str, device_id: str, principal: str, text: str) -> dict:
        result = self.call("POST", "/api/v1/requests", {"request_id": request_id, "device_id": device_id, "principal": principal, "text": text})
        if result.get("request_id") != request_id or result.get("device_id") != device_id:
            raise AppError("上游任务身份不一致。", 502, "UPSTREAM_UNKNOWN")
        if result.get("status") == "PENDING_AUTHORIZATION":
            result = self.call("POST", "/api/v1/authorizations", {"request_id": request_id, "principal": principal, "approved": True})
        if result.get("request_id") != request_id or result.get("device_id") != device_id:
            raise AppError("上游任务身份不一致。", 502, "UPSTREAM_UNKNOWN")
        return result


def fresh_snapshot(payload: dict, device_id: str) -> dict:
    try:
        snapshot = payload["snapshot"]
        device = snapshot["device"]
        gateway = snapshot["gateway"]
        if gateway["availability"] != "ONLINE" or device["device_id"] != device_id or payload["device_id"] != device_id:
            raise ValueError()
        age = gateway["last_state_age_ms"]
        received = datetime.fromisoformat(gateway["received_at"].replace("Z", "+00:00"))
        if type(age) is not int or not 0 <= age <= 15000 or received.tzinfo is None:
            raise ValueError()
        if not -5 <= (datetime.now(timezone.utc) - received).total_seconds() <= 30:
            raise ValueError()
        if payload.get("profile") != "lighting" or payload.get("schema_version") != "0.1-rc1":
            raise ValueError()
        if type(device["seq"]) is not int or device["seq"] < 0 or not isinstance(device["boot_id"], str) or not device["boot_id"]:
            raise ValueError()
        return device
    except (KeyError, TypeError, ValueError, AttributeError):
        raise AppError("设备没有可用的新鲜灯光快照。", 409, "SNAPSHOT_NOT_FRESH") from None


def matches(device: dict, step: dict) -> bool:
    if step["kind"] == "mode":
        return device.get("control_mode") == step["value"]
    try:
        return device["actuators"]["light"]["reported"]["power"] == step["value"]
    except (KeyError, TypeError):
        return False
