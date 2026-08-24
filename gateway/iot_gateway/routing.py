from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from .config import (
    ENV_SCHEMA_VERSION,
    LIGHTING_SCHEMA_VERSION,
    DeviceRoute,
    GatewayConfig,
)
from .contract import ContractCodec, ContractError, ContractMessage, extract_contract_message
from .env_contract import EnvContractCodec


@dataclass(frozen=True)
class RoutedContractMessage:
    route: DeviceRoute
    message: ContractMessage

    @property
    def cloud_device_id(self) -> str:
        return self.message.cloud_device_id

    @property
    def payload(self) -> dict[str, Any]:
        return self.message.payload

    @property
    def event_time(self) -> str:
        return self.message.event_time

    @property
    def type(self) -> str:
        return self.message.type

    @property
    def logical_device_id(self) -> str:
        return self.message.logical_device_id


class ContractSchemaRouter:
    """Route versioned payloads only through an explicitly configured device."""

    def __init__(
        self,
        config: GatewayConfig | Iterable[DeviceRoute],
        lighting_codec: ContractCodec,
        env_codec: EnvContractCodec | None = None,
    ) -> None:
        self.routes = tuple(config.routes if isinstance(config, GatewayConfig) else config)
        self._routes_by_logical = {
            route.logical_device_id: route for route in self.routes
        }
        self.lighting_codec = lighting_codec
        self.env_codec = env_codec
        if any(route.schema_version == ENV_SCHEMA_VERSION for route in self.routes):
            if env_codec is None:
                raise ValueError(
                    "environment device routes require an EnvContractCodec"
                )

    def parse_contract_message(self, raw: bytes | str) -> RoutedContractMessage:
        extracted = extract_contract_message(raw)
        payload = extracted.payload
        logical_device_id = str(payload.get("device_id", ""))
        schema_version = str(payload.get("schema_version", ""))
        configured = self.route_for_logical(logical_device_id)
        route = configured
        if route is not None and (
            route.schema_version != schema_version
            or (route.is_bridge and not extracted.cloud_device_id)
            or (
                extracted.cloud_device_id
                and route.cloud_device_id != extracted.cloud_device_id
            )
        ):
            route = None
        if route is None:
            if configured is None:
                raise ContractError(
                    f"no configured route for logical device {logical_device_id!r}"
                )
            if configured.schema_version != schema_version:
                raise ContractError(
                    f"schema_version {schema_version!r} is not configured for "
                    f"logical device {logical_device_id!r}"
                )
            raise ContractError(
                f"cloud envelope {extracted.cloud_device_id!r} is not allowed for "
                f"logical device {logical_device_id!r}"
            )

        codec = self._codec(route)
        validated = codec.validate_payload(payload)
        allowed_types = (
            ("state", "event", "command_result")
            if route.schema_version == LIGHTING_SCHEMA_VERSION
            else ("state", "event")
        )
        if validated.get("type") not in allowed_types:
            raise ContractError(
                f"device uplink type {validated.get('type')!r} is not allowed for "
                f"schema {route.schema_version}"
            )
        return RoutedContractMessage(
            route=route,
            message=ContractMessage(
                cloud_device_id=extracted.cloud_device_id,
                payload=validated,
                event_time=extracted.event_time,
            ),
        )

    def validate_device_snapshot(
        self, logical_device_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        route = self.require_route(logical_device_id)
        return self._codec(route).validate_device_snapshot(payload)

    def validate_device_event(
        self, logical_device_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        route = self.require_route(logical_device_id)
        return self._codec(route).validate_device_event(payload)

    def validate_command(
        self, payload: dict[str, Any]
    ) -> tuple[DeviceRoute, dict[str, Any]]:
        if not isinstance(payload, dict):
            raise ContractError("command body must be an object")
        logical_device_id = str(payload.get("device_id", ""))
        route = self.require_route(logical_device_id)
        if not route.command_enabled:
            raise ContractError(
                f"logical device {logical_device_id!r} is read-only and does not accept commands"
            )
        if payload.get("schema_version") != route.schema_version:
            raise ContractError(
                f"command schema_version does not match logical device {logical_device_id!r}"
            )
        if route.schema_version != LIGHTING_SCHEMA_VERSION:
            raise ContractError(
                f"schema {route.schema_version} does not define Gateway commands"
            )
        return route, self.lighting_codec.validate_command(payload)

    def validate_tool_execution_result(
        self, logical_device_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        route = self.require_route(logical_device_id)
        if route.schema_version != LIGHTING_SCHEMA_VERSION:
            raise ContractError(
                f"schema {route.schema_version} does not define command results"
            )
        return self.lighting_codec.validate_tool_execution_result(payload)

    def require_route(self, logical_device_id: str) -> DeviceRoute:
        route = self.route_for_logical(logical_device_id)
        if route is None:
            raise ContractError(f"unknown logical device {logical_device_id!r}")
        return route

    def route_for_logical(self, logical_device_id: str) -> DeviceRoute | None:
        return self._routes_by_logical.get(logical_device_id)

    def _codec(self, route: DeviceRoute) -> ContractCodec | EnvContractCodec:
        if route.schema_version == LIGHTING_SCHEMA_VERSION:
            return self.lighting_codec
        if route.schema_version == ENV_SCHEMA_VERSION and self.env_codec is not None:
            return self.env_codec
        raise ContractError(f"no codec configured for schema {route.schema_version}")
