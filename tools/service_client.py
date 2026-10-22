"""Cross-client software client for the Cangjie Product Agent service API.

This is a terminal client, not a Huawei Watch or Harmony hardware adapter. Tokens
are supplied by a named environment variable, never a command-line token value.
The server binds that credential to its principal and client_id. Example:

    python tools/service_client.py --base-url http://127.0.0.1:8790 \
        --principal demo-user --token-env TABLET_SERVICE_TOKEN create \
        --service-id departure-1 --step light room_node_01 "关灯"
    python tools/service_client.py --base-url http://127.0.0.1:8790 \
        --principal demo-user --token-env PHONE_SERVICE_TOKEN get \
        --service-id departure-1

An action must name the exact service_id, action_id, plan_revision, and nonce
reviewed by the user. POST is never retried automatically. After an uncertain
POST, query that same service_id; an explicit retry must reuse the original IDs
and original action content. APPROVE before execute_after only saves approval;
EXECUTE is a separate explicit request once the window opens, not a scheduler.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import http.client
import ipaddress
import json
import math
import os
import re
import sys
from typing import Any
import urllib.error
import urllib.parse
import urllib.request


MAX_RESPONSE_BYTES = 1024 * 1024
ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
TOKEN_ENV_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


class ClientError(Exception):
    """A safe local/transport error, including conservative POST uncertainty."""

    def __init__(self, code: str, message: str, *, uncertain: bool = False):
        super().__init__(message)
        self.code = code
        self.uncertain = uncertain


@dataclass(frozen=True)
class ApiResponse:
    status: int
    body: dict[str, Any]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> None:
        # In particular, never send this credential to a redirect destination.
        return None


def _identifier(value: str, name: str, limit: int = 40) -> str:
    if not isinstance(value, str) or len(value) > limit or not ID_PATTERN.fullmatch(value):
        raise ClientError("INVALID_CLIENT_INPUT", f"{name} must be 1..{limit} ASCII letters, digits, _ or -, starting with a letter or digit")
    return value


def _base_url(value: str) -> str:
    try:
        parts = urllib.parse.urlsplit(value)
        port = parts.port
    except ValueError as error:
        raise ClientError("INVALID_DEPLOYMENT", "invalid Agent base URL") from error
    if (parts.scheme not in {"http", "https"} or not parts.hostname or
            parts.username is not None or parts.password is not None or
            parts.query or parts.fragment or parts.path not in {"", "/"} or
            any(ord(char) <= 32 or ord(char) == 127 for char in value)):
        raise ClientError("INVALID_DEPLOYMENT", "Agent base URL must contain only an http(s) origin")
    if port is not None and not 1 <= port <= 65535:
        raise ClientError("INVALID_DEPLOYMENT", "invalid Agent port")
    if parts.scheme == "http":
        try:
            local = ipaddress.ip_address(parts.hostname).is_loopback
        except ValueError:
            local = parts.hostname.lower() == "localhost"
        if not local:
            raise ClientError("INVALID_DEPLOYMENT", "remote Agent credentials require HTTPS; HTTP is restricted to loopback")
    return value.rstrip("/")


class ServiceClient:
    """One credential-bound terminal channel; no device or Gateway access."""

    def __init__(self, base_url: str, principal: str, token: str, *, timeout: float = 10):
        self.base_url = _base_url(base_url)
        if not isinstance(principal, str) or not principal or principal != principal.strip():
            raise ClientError("INVALID_CLIENT_INPUT", "principal must be nonempty and unpadded")
        if (not isinstance(token, str) or not token or
                any(ord(char) <= 32 or ord(char) >= 127 for char in token)):
            raise ClientError("INVALID_DEPLOYMENT", "client credential must be nonempty ASCII without whitespace")
        if not math.isfinite(timeout) or not 0.1 <= timeout <= 120:
            raise ClientError("INVALID_CLIENT_INPUT", "timeout must be between 0.1 and 120 seconds")
        self.principal = principal
        self._token = token
        self.timeout = timeout
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    @classmethod
    def from_environment(cls, base_url: str, principal: str,
                         token_env: str = "JBG_AGENT_CLIENT_TOKEN", *, timeout: float = 10) -> ServiceClient:
        if not TOKEN_ENV_PATTERN.fullmatch(token_env):
            raise ClientError("INVALID_DEPLOYMENT", "token-env must be an environment variable name")
        token = os.environ.get(token_env, "")
        if not token:
            raise ClientError("INVALID_DEPLOYMENT", "client credential environment variable is empty")
        return cls(base_url, principal, token, timeout=timeout)

    def create(self, service_id: str, steps: list[dict[str, str]], *,
               confirmation_ttl_seconds: int | None = None,
               execute_after: int | None = None, execute_before: int | None = None) -> ApiResponse:
        _identifier(service_id, "service_id")
        if not 1 <= len(steps) <= 8:
            raise ClientError("INVALID_CLIENT_INPUT", "a service requires 1..8 steps")
        seen: set[str] = set()
        copied: list[dict[str, str]] = []
        for step in steps:
            if set(step) != {"step_id", "device_id", "text"}:
                raise ClientError("INVALID_CLIENT_INPUT", "step fields must be step_id, device_id, text")
            step_id = _identifier(step["step_id"], "step_id")
            if step_id in seen:
                raise ClientError("INVALID_CLIENT_INPUT", "step_id must be unique within a service")
            seen.add(step_id)
            for name in ("device_id", "text"):
                if not isinstance(step[name], str) or not step[name].strip():
                    raise ClientError("INVALID_CLIENT_INPUT", f"step {name} must be nonempty")
            copied.append(dict(step))
        payload: dict[str, Any] = {"service_id": service_id, "principal": self.principal, "steps": copied}
        for name, value in (("confirmation_ttl_seconds", confirmation_ttl_seconds),
                            ("execute_after", execute_after), ("execute_before", execute_before)):
            if value is not None:
                if type(value) is not int:
                    raise ClientError("INVALID_CLIENT_INPUT", f"{name} must be an integer")
                payload[name] = value
        return self._request("POST", "/api/v1/services", service_id, payload)

    def get(self, service_id: str) -> ApiResponse:
        _identifier(service_id, "service_id")
        query = urllib.parse.urlencode({"service_id": service_id, "principal": self.principal})
        return self._request("GET", "/api/v1/services?" + query, service_id)

    def act(self, service_id: str, *, action_id: str, plan_revision: int,
            nonce: str, action: str) -> ApiResponse:
        _identifier(service_id, "service_id")
        _identifier(action_id, "action_id", 64)
        if type(plan_revision) is not int or plan_revision < 1:
            raise ClientError("INVALID_CLIENT_INPUT", "plan_revision must be a positive integer")
        if not isinstance(nonce, str) or not nonce or nonce != nonce.strip():
            raise ClientError("INVALID_CLIENT_INPUT", "nonce must match the reviewed server record")
        if action not in {"APPROVE", "DENY", "EXECUTE"}:
            raise ClientError("INVALID_CLIENT_INPUT", "action must be APPROVE, DENY or EXECUTE")
        return self._request("POST", "/api/v1/service-actions", service_id, {
            "service_id": service_id, "principal": self.principal, "action_id": action_id,
            "plan_revision": plan_revision, "nonce": nonce, "action": action,
        })

    def redact(self, value: Any) -> Any:
        # Server errors are untrusted too; an echo must not print the credential.
        if isinstance(value, str):
            return value.replace(self._token, "[REDACTED]")
        if isinstance(value, dict):
            return {self.redact(key): self.redact(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.redact(item) for item in value]
        return value

    def _request(self, method: str, path: str, service_id: str,
                 payload: dict[str, Any] | None = None) -> ApiResponse:
        headers = {"Accept": "application/json", "Authorization": "Bearer " + self._token}
        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            response = self._opener.open(request, timeout=self.timeout)
        except urllib.error.HTTPError as error:
            response = error
        except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException) as error:
            raise self._transport_error(method) from error
        try:
            with response:
                status = int(response.status)
                content = response.read(MAX_RESPONSE_BYTES + 1)
        except (OSError, ValueError, http.client.HTTPException) as error:
            raise self._transport_error(method) from error
        if 300 <= status < 400:
            raise self._transport_error(method, "Agent redirect refused")
        if method == "POST" and status >= 500:
            raise self._transport_error(method, "Agent could not confirm the POST result")
        try:
            if len(content) > MAX_RESPONSE_BYTES:
                raise ValueError("oversized response")
            body = json.loads(content.decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError("response must be an object")
            if 200 <= status < 300:
                if body.get("service_id") != service_id or body.get("principal") != self.principal:
                    raise ValueError("response identity mismatch")
        except (ValueError, UnicodeError) as error:
            raise self._transport_error(method, "invalid or mismatched Agent response") from error
        return ApiResponse(status, body)

    @staticmethod
    def _transport_error(method: str, detail: str = "Agent transport failed") -> ClientError:
        if method == "POST":
            return ClientError("POST_RESULT_UNCERTAIN", detail +
                               "; query the same service_id; do not create a replacement service or action", uncertain=True)
        return ClientError("READ_FAILED", detail + "; retry GET with the same service_id")


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="Cangjie service software client (no device evidence)")
    result.add_argument("--base-url", required=True)
    result.add_argument("--principal", required=True, help="must match the server credential mapping")
    result.add_argument("--token-env", default="JBG_AGENT_CLIENT_TOKEN", help="environment variable name, never its token value")
    result.add_argument("--timeout", type=float, default=10)
    commands = result.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="create a service plan; cannot execute without approval")
    create.add_argument("--service-id", required=True)
    create.add_argument("--step", nargs=3, action="append", metavar=("STEP_ID", "DEVICE_ID", "TEXT"), required=True)
    create.add_argument("--confirmation-ttl-seconds", type=int)
    create.add_argument("--execute-after", type=int, help="Unix seconds; omitted means server current time")
    create.add_argument("--execute-before", type=int, help="Unix seconds; execution deadline")
    query = commands.add_parser("get", help="recover the same service from another credential-bound client")
    query.add_argument("--service-id", required=True)
    act = commands.add_parser("act", help="send an explicit decision bound to the reviewed plan")
    act.add_argument("--service-id", required=True)
    act.add_argument("--action-id", required=True, help="reuse this ID and exact content if explicitly retrying")
    act.add_argument("--plan-revision", type=int, required=True)
    act.add_argument("--nonce", required=True)
    act.add_argument("--action", choices=("APPROVE", "DENY", "EXECUTE"), required=True)
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    client: ServiceClient | None = None
    try:
        client = ServiceClient.from_environment(args.base_url, args.principal, args.token_env, timeout=args.timeout)
        if args.command == "create":
            steps = [dict(zip(("step_id", "device_id", "text"), values)) for values in args.step]
            response = client.create(args.service_id, steps, confirmation_ttl_seconds=args.confirmation_ttl_seconds,
                                     execute_after=args.execute_after, execute_before=args.execute_before)
        elif args.command == "get":
            response = client.get(args.service_id)
        else:
            response = client.act(args.service_id, action_id=args.action_id, plan_revision=args.plan_revision,
                                  nonce=args.nonce, action=args.action)
        output = {"evidence": "SOFTWARE_CLIENT_ONLY", "http_status": response.status,
                  "response": client.redact(response.body)}
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0 if 200 <= response.status < 300 else 1
    except ClientError as error:
        output = {"evidence": "SOFTWARE_CLIENT_ONLY", "code": error.code, "message": str(error),
                  "uncertain": error.uncertain, "service_id": args.service_id}
        if client is not None:
            output = client.redact(output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    sys.exit(main())
