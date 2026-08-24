from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jsonschema


class ContractError(ValueError):
    pass


@dataclass(frozen=True)
class PropertyReport:
    cloud_device_id: str
    service_id: str
    properties: dict[str, Any]
    event_time: str = ""


@dataclass(frozen=True)
class ContractMessage:
    cloud_device_id: str
    payload: dict[str, Any]
    event_time: str = ""

    @property
    def type(self) -> str:
        return str(self.payload.get("type", ""))

    @property
    def logical_device_id(self) -> str:
        return str(self.payload.get("device_id", ""))


class ContractCodec:
    def __init__(self, schema_path: str | Path) -> None:
        self.schema_path = Path(schema_path)
        schema = json.loads(self.schema_path.read_text(encoding="utf-8"))
        validator_class = jsonschema.validators.validator_for(schema)
        validator_class.check_schema(schema)
        self._validator = validator_class(schema, format_checker=jsonschema.FormatChecker())

    def validate_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Validate one complete frozen-contract document and return a copy."""
        if not isinstance(payload, dict):
            raise ContractError("Device Contract payload must be an object")
        errors = sorted(self._validator.iter_errors(payload), key=lambda error: list(error.path))
        if errors:
            path = ".".join(str(part) for part in errors[0].absolute_path)
            prefix = f"{path}: " if path else ""
            raise ContractError(prefix + errors[0].message)
        return copy.deepcopy(payload)

    def validate_device_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        validated = self.validate_payload(payload)
        if validated.get("type") != "event":
            raise ContractError("payload is not a DeviceEvent")
        return validated

    def validate_command(self, payload: dict[str, Any]) -> dict[str, Any]:
        validated = self.validate_payload(payload)
        if validated.get("type") != "command":
            raise ContractError("payload is not a Command")
        return validated

    def validate_device_snapshot(self, payload: dict[str, Any]) -> dict[str, Any]:
        validated = self.validate_payload(payload)
        if set(validated) != {"device", "gateway"}:
            raise ContractError("payload is not a DeviceSnapshot")
        return validated

    def validate_tool_execution_result(self, payload: dict[str, Any]) -> dict[str, Any]:
        validated = self.validate_payload(payload)
        if validated.get("status") not in ("SUCCESS", "FAILED", "UNKNOWN"):
            raise ContractError("payload is not a ToolExecutionResult")
        return validated

    def parse_property_report(self, raw: bytes | str) -> PropertyReport:
        document = _json_object(raw)
        body, header = _body_and_header(document)
        services = body.get("services")
        if not isinstance(services, list):
            raise ContractError("property report does not contain services")
        service = next((item for item in services if isinstance(item, dict)), None)
        if service is None or not isinstance(service.get("properties"), dict):
            raise ContractError("property report does not contain service properties")
        cloud_device_id = _first_text(
            document.get("device_id"),
            body.get("device_id"),
            header.get("device_id"),
            body.get("object_device_id"),
        )
        return PropertyReport(
            cloud_device_id=cloud_device_id,
            service_id=str(service.get("service_id", "")),
            properties=dict(service["properties"]),
            event_time=str(service.get("event_time", body.get("event_time", ""))),
        )

    def parse_contract_message(self, raw: bytes | str) -> ContractMessage:
        extracted = extract_contract_message(raw)
        payload = self.validate_payload(extracted.payload)
        if payload.get("type") not in ("state", "event", "command_result"):
            raise ContractError("device message must be state, event or command_result")
        return ContractMessage(
            cloud_device_id=extracted.cloud_device_id,
            payload=payload,
            event_time=extracted.event_time,
        )


def extract_contract_message(raw: bytes | str) -> ContractMessage:
    """Extract an unvalidated versioned payload from an IoTDA envelope.

    Schema selection belongs to the configured route, so extraction accepts
    any non-empty ``schema_version`` and leaves semantic validation to the
    corresponding codec.
    """

    document = _json_object(raw)
    body, header = _body_and_header(document)
    cloud_device_id = _first_text(
        document.get("device_id"),
        body.get("device_id"),
        header.get("device_id"),
        body.get("object_device_id"),
    )
    content = _find_contract_content(body)
    if content is None:
        raise ContractError("device message does not contain versioned contract content")
    payload, message_envelope = _unwrap_contract_content(content)
    cloud_device_id = cloud_device_id or _first_text(
        message_envelope.get("object_device_id"), message_envelope.get("device_id")
    )
    return ContractMessage(
        cloud_device_id=cloud_device_id,
        payload=payload,
        event_time=_first_text(body.get("event_time"), document.get("event_time")),
    )


def _json_object(raw: bytes | str) -> dict[str, Any]:
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    try:
        value = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ContractError(f"invalid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ContractError("JSON root must be an object")
    return value


def _body_and_header(document: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    notify = document.get("notify_data")
    if isinstance(notify, dict):
        body = notify.get("body")
        header = notify.get("header")
        return (
            body if isinstance(body, dict) else document,
            header if isinstance(header, dict) else {},
        )
    return document, {}


def _find_contract_content(body: dict[str, Any]) -> Any:
    if "content" in body:
        return body["content"]
    message = body.get("message")
    if isinstance(message, dict) and "content" in message:
        return message["content"]
    properties = body.get("properties")
    if isinstance(properties, dict) and "content" in properties:
        return properties["content"]
    return None


def _unwrap_contract_content(content: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    envelope: dict[str, Any] = {}
    current = content
    for _depth in range(4):
        if isinstance(current, str):
            current = _json_object(current)
        if not isinstance(current, dict):
            break
        if (
            isinstance(current.get("schema_version"), str)
            and current.get("schema_version")
            and isinstance(current.get("type"), str)
            and isinstance(current.get("device_id"), str)
        ):
            return current, envelope
        envelope = current
        nested = _find_contract_content(current)
        if nested is None:
            break
        current = nested
    raise ContractError("device message content does not contain a versioned contract payload")


def _first_text(*values: Any) -> str:
    for value in values:
        if isinstance(value, str) and value:
            return value
    return ""
