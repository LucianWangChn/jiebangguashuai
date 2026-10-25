"""Conversation client for the finals voice loop.

The tablet/desktop voice layer sends recognized text to the LLM gateway. The
LLM may choose an intent and spoken wording, but device-changing actions still
flow through Product Agent authorization, Planner, Tool and Gateway.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any


DEFAULT_CONVERSATION_BASE = "http://127.0.0.1:8795"


@dataclass(frozen=True)
class ConversationTurn:
    payload: dict[str, Any]

    @property
    def request_id(self) -> str:
        return str(self.payload.get("request_id", ""))

    @property
    def status(self) -> str:
        return str(self.payload.get("status", ""))

    @property
    def needs_authorization(self) -> bool:
        return self.status == "PENDING_AUTHORIZATION"

    @property
    def speech(self) -> str:
        return str(self.payload.get("speech", "")).strip()

    @property
    def speech_preset(self) -> str | None:
        value = self.payload.get("speech_preset")
        return str(value) if value else None


class ConversationClient:
    def __init__(
        self,
        base_url: str = DEFAULT_CONVERSATION_BASE,
        token: str = "",
        *,
        principal: str = "xiaoxing",
        device_id: str = "room_node_01",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token.strip()
        self.principal = principal.strip() or "xiaoxing"
        self.device_id = device_id.strip() or "room_node_01"
        if not self.token:
            raise ValueError("conversation token is required")

    @classmethod
    def from_environment(cls) -> "ConversationClient":
        token = os.getenv("JBG_AGENT_API_TOKEN", "").strip()
        return cls(
            os.getenv("JBG_LLM_GATEWAY_URL", DEFAULT_CONVERSATION_BASE),
            token,
            principal=os.getenv("JBG_VOICE_PRINCIPAL", "xiaoxing"),
            device_id=os.getenv("JBG_DEVICE_ID", "room_node_01"),
        )

    def _http(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": "Bearer " + self.token,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            raise RuntimeError(f"conversation HTTP {exc.code}: {raw[:200]}") from exc
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise RuntimeError("conversation response must be a JSON object")
        return value

    def submit(self, text: str, *, request_id: str | None = None) -> ConversationTurn:
        normalized = text.strip()
        if not normalized:
            raise ValueError("conversation text must not be empty")
        rid = request_id or ("voice-" + uuid.uuid4().hex)
        payload = self._http(
            "/api/v1/requests",
            {
                "request_id": rid,
                "device_id": self.device_id,
                "principal": self.principal,
                "text": normalized,
            },
        )
        return ConversationTurn(payload)

    def authorize(self, request_id: str, approved: bool) -> ConversationTurn:
        rid = request_id.strip()
        if not rid:
            raise ValueError("request_id is required for authorization")
        payload = self._http(
            "/api/v1/authorizations",
            {"request_id": rid, "approved": bool(approved), "principal": self.principal},
        )
        return ConversationTurn(payload)