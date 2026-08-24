from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema

from .contract import ContractError


class EnvContractError(ContractError):
    pass


SCHEMA_VERSION = "0.2-env-draft1"


class EnvContractCodec:
    """Codec for the heterogeneous environment-sensing contract v0.2-env-draft1.

    Coexists with the lighting ContractCodec (0.1-rc1); Gateway selects the
    codec by payload ``schema_version``. The contract stays DRAFT until the
    freeze conditions in env-sensing-contract.md section 9 are met.
    """

    def __init__(self, schema_path: str | Path) -> None:
        self.schema_path = Path(schema_path)
        schema = json.loads(self.schema_path.read_text(encoding="utf-8"))
        validator_class = jsonschema.validators.validator_for(schema)
        validator_class.check_schema(schema)
        self._validator = validator_class(schema, format_checker=jsonschema.FormatChecker())

    def validate_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise EnvContractError("env payload must be an object")
        schema_version = payload.get("schema_version")
        device = payload.get("device")
        if schema_version is None and isinstance(device, dict):
            schema_version = device.get("schema_version")
        if schema_version is not None and schema_version != SCHEMA_VERSION:
            raise EnvContractError(f"payload schema_version is not {SCHEMA_VERSION}")
        errors = sorted(self._validator.iter_errors(payload), key=lambda error: list(error.path))
        if errors:
            path = ".".join(str(part) for part in errors[0].absolute_path)
            prefix = f"{path}: " if path else ""
            raise EnvContractError(prefix + errors[0].message)
        return copy.deepcopy(payload)

    def validate_state(self, payload: dict[str, Any]) -> dict[str, Any]:
        validated = self.validate_payload(payload)
        if validated.get("type") != "state":
            raise EnvContractError("payload is not an EnvDeviceState")
        return validated

    def validate_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        validated = self.validate_payload(payload)
        if validated.get("type") != "event":
            raise EnvContractError("payload is not an EnvDeviceEvent")
        return validated

    def validate_device_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.validate_event(payload)

    def validate_device_snapshot(self, payload: dict[str, Any]) -> dict[str, Any]:
        validated = self.validate_payload(payload)
        if set(validated) != {"device", "gateway"}:
            raise EnvContractError("payload is not an EnvDeviceSnapshot")
        return validated
