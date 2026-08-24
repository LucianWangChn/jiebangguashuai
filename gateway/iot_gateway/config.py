from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


CONTROL_OWNERS = ("presence_policy", "agent")
LIGHTING_SCHEMA_VERSION = "0.1-rc1"
ENV_SCHEMA_VERSION = "0.2-env-draft1"
SUPPORTED_SCHEMA_VERSIONS = (LIGHTING_SCHEMA_VERSION, ENV_SCHEMA_VERSION)


def validate_control_owner(value: str) -> str:
    control_owner = str(value).strip()
    if control_owner not in CONTROL_OWNERS:
        allowed = ", ".join(CONTROL_OWNERS)
        raise ValueError(f"invalid control_owner: {control_owner!r}; expected one of: {allowed}")
    return control_owner


def _env(*names: str, default: str = "") -> str:
    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return default


def _region(endpoint: str) -> str:
    match = re.search(r"(cn-[a-z]+-\d+|ap-[a-z]+-\d+|[a-z]+-[a-z]+-\d+)", endpoint)
    return match.group(1) if match else ""


@dataclass(frozen=True)
class DeviceRoute:
    """One explicit logical-device ingress and schema profile.

    ``cloud_device_id`` identifies the IoTDA envelope accepted for this
    logical payload. A bridged payload therefore names the bridge cloud device
    here and must also name ``bridge_via_logical_device_id``; sharing an
    envelope alone never grants attribution.
    """

    logical_device_id: str
    cloud_device_id: str
    product_id: str
    service_id: str = "smarthome"
    schema_version: str = LIGHTING_SCHEMA_VERSION
    property_topic: str = ""
    contract_topic: str = "device_contract"
    command_enabled: bool = False
    bridge_via_logical_device_id: str = ""
    primary: bool = False

    def __post_init__(self) -> None:
        for name in (
            "logical_device_id",
            "cloud_device_id",
            "product_id",
            "service_id",
            "schema_version",
            "property_topic",
            "contract_topic",
            "bridge_via_logical_device_id",
        ):
            object.__setattr__(self, name, str(getattr(self, name)).strip())
        if self.schema_version not in SUPPORTED_SCHEMA_VERSIONS:
            allowed = ", ".join(SUPPORTED_SCHEMA_VERSIONS)
            raise ValueError(
                f"unsupported route schema_version: {self.schema_version!r}; "
                f"expected one of: {allowed}"
            )
        if not self.contract_topic:
            raise ValueError("device route contract_topic is required")
        if self.schema_version == ENV_SCHEMA_VERSION:
            if self.command_enabled:
                raise ValueError("environment sensing routes are read-only")
            if self.property_topic:
                raise ValueError(
                    "environment sensing routes cannot consume lighting property reports"
                )

    @property
    def is_bridge(self) -> bool:
        return bool(self.bridge_via_logical_device_id)


@dataclass(frozen=True)
class GatewayConfig:
    endpoint: str
    project_id: str
    iam_endpoint: str
    iam_domain: str
    iam_user: str
    iam_password: str
    instance_id: str
    app_broker: str
    app_access_key: str
    app_access_code: str
    cloud_device_id: str
    logical_device_id: str
    product_id: str
    service_id: str = "smarthome"
    property_topic: str = "sensor_data"
    contract_topic: str = "device_contract"
    command_timeout_seconds: float = 10.0
    shadow_timeout_seconds: float = 8.0
    stale_after_seconds: float = 15.0
    control_owner: str = "presence_policy"
    routes: tuple[DeviceRoute, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "control_owner", validate_control_owner(self.control_owner))
        routes = tuple(self.routes)
        if not routes and any(
            (self.cloud_device_id, self.logical_device_id, self.product_id)
        ):
            routes = (
                DeviceRoute(
                    logical_device_id=self.logical_device_id,
                    cloud_device_id=self.cloud_device_id,
                    product_id=self.product_id,
                    service_id=self.service_id,
                    schema_version=LIGHTING_SCHEMA_VERSION,
                    property_topic=self.property_topic,
                    contract_topic=self.contract_topic,
                    command_enabled=True,
                    primary=True,
                ),
            )
        if not routes:
            object.__setattr__(self, "routes", ())
            return
        if not all(isinstance(route, DeviceRoute) for route in routes):
            raise ValueError("GatewayConfig.routes must contain DeviceRoute values")

        primary_indexes = [index for index, route in enumerate(routes) if route.primary]
        if len(primary_indexes) > 1:
            raise ValueError("exactly zero or one device route may be primary")
        if primary_indexes:
            primary_index = primary_indexes[0]
        else:
            matching_indexes = [
                index
                for index, route in enumerate(routes)
                if route.logical_device_id == self.logical_device_id
                and (
                    not self.cloud_device_id
                    or route.cloud_device_id == self.cloud_device_id
                )
            ]
            primary_index = matching_indexes[0] if matching_indexes else 0
            routes = tuple(
                replace(route, primary=index == primary_index)
                for index, route in enumerate(routes)
            )

        by_logical: dict[str, DeviceRoute] = {}
        for index, route in enumerate(routes):
            prefix = f"routes[{index}]"
            missing = [
                name
                for name in ("logical_device_id", "cloud_device_id", "product_id", "service_id")
                if not str(getattr(route, name)).strip()
            ]
            if missing:
                raise ValueError(
                    f"missing gateway device route configuration in {prefix}: "
                    + ", ".join(missing)
                )
            if route.logical_device_id in by_logical:
                raise ValueError(
                    f"duplicate logical_device_id in gateway routes: "
                    f"{route.logical_device_id}"
                )
            by_logical[route.logical_device_id] = route

        for route in routes:
            bridge_id = route.bridge_via_logical_device_id
            if not bridge_id:
                continue
            if route.command_enabled:
                raise ValueError(
                    f"bridge route {route.logical_device_id} cannot enable cloud commands"
                )
            if bridge_id == route.logical_device_id:
                raise ValueError("a device route cannot bridge through itself")
            bridge = by_logical.get(bridge_id)
            if bridge is None:
                raise ValueError(
                    f"bridge route {route.logical_device_id} references unknown "
                    f"logical device {bridge_id}"
                )
            if bridge.cloud_device_id != route.cloud_device_id:
                raise ValueError(
                    f"bridge route {route.logical_device_id} must use the cloud envelope "
                    f"of {bridge_id}"
                )
            if bridge.product_id != route.product_id:
                raise ValueError(
                    f"bridge route {route.logical_device_id} must use the cloud product "
                    f"of {bridge_id}"
                )

        by_cloud: dict[str, list[DeviceRoute]] = {}
        for route in routes:
            by_cloud.setdefault(route.cloud_device_id, []).append(route)
        for cloud_device_id, shared_routes in by_cloud.items():
            if len(shared_routes) == 1:
                continue
            owners = [route for route in shared_routes if not route.is_bridge]
            if len(owners) != 1:
                logical_ids = ", ".join(
                    sorted(route.logical_device_id for route in shared_routes)
                )
                raise ValueError(
                    f"shared cloud envelope {cloud_device_id} requires exactly one "
                    f"direct owner and explicit bridge_via for every other route: "
                    f"{logical_ids}"
                )
            owner = owners[0]
            for route in shared_routes:
                if route is owner:
                    continue
                if route.bridge_via_logical_device_id != owner.logical_device_id:
                    raise ValueError(
                        f"shared cloud envelope route {route.logical_device_id} must "
                        f"bridge through direct owner {owner.logical_device_id}"
                    )

        primary = routes[primary_index]
        property_topics = {route.property_topic for route in routes if route.property_topic}
        contract_topics = {route.contract_topic for route in routes if route.contract_topic}
        overlap = sorted(property_topics & contract_topics)
        if overlap:
            raise ValueError(
                "MQTT topics cannot be both property and contract routes: "
                + ", ".join(overlap)
            )
        if self.control_owner == "presence_policy" and (
            primary.schema_version != LIGHTING_SCHEMA_VERSION
            or not primary.command_enabled
        ):
            raise ValueError(
                "control_owner=presence_policy requires a command-enabled lighting primary route"
            )
        object.__setattr__(self, "routes", routes)
        # Preserve the long-standing scalar interface as an alias to the
        # selected primary route. Existing cloud/CLI code remains compatible.
        object.__setattr__(self, "cloud_device_id", primary.cloud_device_id)
        object.__setattr__(self, "logical_device_id", primary.logical_device_id)
        object.__setattr__(self, "product_id", primary.product_id)
        object.__setattr__(self, "service_id", primary.service_id)
        object.__setattr__(self, "property_topic", primary.property_topic)
        object.__setattr__(self, "contract_topic", primary.contract_topic)

    @classmethod
    def from_sources(cls, path: str | Path | None = None) -> "GatewayConfig":
        document: dict[str, Any] = {}
        if path is not None:
            config_path = Path(path)
            if config_path.exists():
                document = json.loads(config_path.read_text(encoding="utf-8"))
        cloud = _object(document.get("cloud"), "cloud")
        device = _object(document.get("device"), "device")
        topics = _object(document.get("topics"), "topics")
        runtime = _object(document.get("runtime"), "runtime")

        route_documents = document.get("devices")
        if route_documents is not None and device:
            raise ValueError("gateway config cannot define both device and devices")
        if route_documents is not None and not isinstance(route_documents, list):
            raise ValueError("gateway config devices must be an array")
        routes = _parse_routes(route_documents or [], topics)
        primary = next((route for route in routes if route.primary), routes[0] if routes else None)

        endpoint = _env(
            "HUAWEICLOUD_IOTDA_ENDPOINT",
            "IOTDA_ENDPOINT",
            default=str(cloud.get("endpoint", "")),
        ).rstrip("/")
        instance_id = _env("IOTDA_INSTANCE_ID", default=str(cloud.get("instance_id", "")))
        broker = _env("IOTDA_APP_BROKER", default=str(cloud.get("app_broker", "")))
        region = _region(endpoint)
        endpoint_host = urlparse(endpoint).hostname or ""
        if not broker and ".iotda-app." in endpoint_host:
            broker = endpoint_host
        elif not broker and instance_id and region:
            broker = f"{instance_id}.st1.iotda-app.{region}.myhuaweicloud.com"

        default_cloud_id = primary.cloud_device_id if primary else str(device.get("cloud_device_id", ""))
        default_logical_id = (
            primary.logical_device_id if primary else str(device.get("logical_device_id", ""))
        )
        default_product_id = primary.product_id if primary else str(device.get("product_id", ""))
        cloud_device_id = _env("GATEWAY_CLOUD_DEVICE_ID", default=default_cloud_id)
        logical_device_id = _env("GATEWAY_LOGICAL_DEVICE_ID", default=default_logical_id)
        product_id = _env("GATEWAY_PRODUCT_ID", default=default_product_id)
        if routes and primary is not None:
            primary_index = routes.index(primary)
            previous_primary_logical_id = primary.logical_device_id
            previous_primary_cloud_id = primary.cloud_device_id
            routes = tuple(
                replace(
                    route,
                    cloud_device_id=cloud_device_id,
                    logical_device_id=logical_device_id,
                    product_id=product_id,
                )
                if index == primary_index
                else replace(
                    route,
                    cloud_device_id=(
                        cloud_device_id
                        if route.bridge_via_logical_device_id
                        == previous_primary_logical_id
                        and route.cloud_device_id == previous_primary_cloud_id
                        else route.cloud_device_id
                    ),
                    product_id=(
                        product_id
                        if route.bridge_via_logical_device_id
                        == previous_primary_logical_id
                        and route.cloud_device_id == previous_primary_cloud_id
                        else route.product_id
                    ),
                    bridge_via_logical_device_id=(
                        logical_device_id
                        if route.bridge_via_logical_device_id
                        == previous_primary_logical_id
                        else route.bridge_via_logical_device_id
                    ),
                )
                for index, route in enumerate(routes)
            )

        return cls(
            endpoint=endpoint,
            project_id=_env(
                "HUAWEICLOUD_PROJECT_ID", "PROJECT_ID", default=str(cloud.get("project_id", ""))
            ),
            iam_endpoint=_env(
                "HUAWEICLOUD_IAM_ENDPOINT",
                "IAM_ENDPOINT",
                default=str(cloud.get("iam_endpoint", "https://iam.myhuaweicloud.com")),
            ).rstrip("/"),
            iam_domain=_env(
                "HUAWEICLOUD_IAM_DOMAIN", "IAM_DOMAIN_NAME", default=str(cloud.get("iam_domain", ""))
            ),
            iam_user=_env(
                "HUAWEICLOUD_IAM_USER", "IAM_USERNAME", default=str(cloud.get("iam_user", ""))
            ),
            iam_password=_env("HUAWEICLOUD_IAM_PASSWORD", "IAM_PASSWORD"),
            instance_id=instance_id,
            app_broker=broker,
            app_access_key=_env("IOTDA_APP_ACCESS_KEY"),
            app_access_code=_env("IOTDA_APP_ACCESS_CODE"),
            cloud_device_id=cloud_device_id,
            logical_device_id=logical_device_id,
            product_id=product_id,
            service_id=(primary.service_id if primary else str(device.get("service_id", "smarthome"))),
            property_topic=(
                primary.property_topic
                if primary
                else str(topics.get("properties", "sensor_data"))
            ),
            contract_topic=(
                primary.contract_topic
                if primary
                else str(topics.get("contract", "device_contract"))
            ),
            command_timeout_seconds=float(runtime.get("command_timeout_seconds", 10)),
            shadow_timeout_seconds=float(runtime.get("shadow_timeout_seconds", 8)),
            stale_after_seconds=float(runtime.get("stale_after_seconds", 15)),
            control_owner=_env(
                "GATEWAY_CONTROL_OWNER",
                default=str(runtime.get("control_owner", "presence_policy")),
            ),
            routes=routes,
        )

    @property
    def primary_route(self) -> DeviceRoute:
        route = next((item for item in self.routes if item.primary), None)
        if route is None:
            raise ValueError("gateway has no primary device route")
        return route

    @property
    def property_topics(self) -> tuple[str, ...]:
        return tuple(sorted({route.property_topic for route in self.routes if route.property_topic}))

    @property
    def contract_topics(self) -> tuple[str, ...]:
        return tuple(sorted({route.contract_topic for route in self.routes if route.contract_topic}))

    @property
    def mqtt_topics(self) -> tuple[str, ...]:
        return tuple(sorted(set(self.property_topics) | set(self.contract_topics)))

    def route_for_logical(self, logical_device_id: str) -> DeviceRoute | None:
        return next(
            (route for route in self.routes if route.logical_device_id == logical_device_id),
            None,
        )

    def match_contract_route(
        self, logical_device_id: str, schema_version: str, cloud_device_id: str
    ) -> DeviceRoute | None:
        route = self.route_for_logical(logical_device_id)
        if route is None or route.schema_version != schema_version:
            return None
        if route.is_bridge and not cloud_device_id:
            return None
        if cloud_device_id and route.cloud_device_id != cloud_device_id:
            return None
        return route

    def match_property_route(
        self, cloud_device_id: str, service_id: str
    ) -> DeviceRoute | None:
        matches = [
            route
            for route in self.routes
            if route.property_topic
            and route.schema_version == LIGHTING_SCHEMA_VERSION
            and route.service_id == service_id
            and (not cloud_device_id or route.cloud_device_id == cloud_device_id)
        ]
        return matches[0] if len(matches) == 1 else None

    def require_cloud_api(self) -> None:
        self._require(
            "endpoint",
            "project_id",
            "iam_domain",
            "iam_user",
            "iam_password",
            "instance_id",
        )

    def require_device(self) -> None:
        if not self.routes:
            raise ValueError("missing gateway configuration: device routes")
        self._require("cloud_device_id", "logical_device_id", "product_id")

    def require_mqtt(self) -> None:
        self._require("app_broker", "app_access_key", "app_access_code", "instance_id")
        if not self.mqtt_topics:
            raise ValueError("missing gateway configuration: MQTT topics")

    def _require(self, *names: str) -> None:
        missing = [name for name in names if not str(getattr(self, name, "")).strip()]
        if missing:
            raise ValueError("missing gateway configuration: " + ", ".join(missing))

    def redacted(self) -> dict[str, Any]:
        result = asdict(self)
        for name in (
            "iam_domain",
            "iam_user",
            "iam_password",
            "app_access_key",
            "app_access_code",
        ):
            result[name] = "[SET]" if result[name] else "[MISSING]"
        return result


def _object(value: Any, name: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"gateway config {name} must be an object")
    return value


def _parse_routes(values: list[Any], topics: dict[str, Any]) -> tuple[DeviceRoute, ...]:
    routes: list[DeviceRoute] = []
    explicit_primary = False
    for index, value in enumerate(values):
        if not isinstance(value, dict):
            raise ValueError(f"gateway config devices[{index}] must be an object")
        schema_version = str(value.get("schema_version", LIGHTING_SCHEMA_VERSION)).strip()
        primary = _boolean(value.get("primary", False), f"devices[{index}].primary")
        explicit_primary = explicit_primary or primary
        property_default = (
            str(topics.get("properties", "sensor_data"))
            if schema_version == LIGHTING_SCHEMA_VERSION
            else ""
        )
        # Route collections are least-privilege by default. The legacy single
        # ``device`` object remains command-enabled through its compatibility
        # conversion, while every new collection entry must opt in explicitly.
        command_default = False
        routes.append(
            DeviceRoute(
                logical_device_id=str(value.get("logical_device_id", "")),
                cloud_device_id=str(value.get("cloud_device_id", "")),
                product_id=str(value.get("product_id", "")),
                service_id=str(value.get("service_id", "smarthome")),
                schema_version=schema_version,
                property_topic=_optional_text(value.get("property_topic", property_default)),
                contract_topic=str(
                    value.get("contract_topic", topics.get("contract", "device_contract"))
                ),
                command_enabled=_boolean(
                    value.get("command_enabled", command_default),
                    f"devices[{index}].command_enabled",
                ),
                bridge_via_logical_device_id=str(
                    value.get("bridge_via_logical_device_id", "")
                ),
                primary=primary,
            )
        )
    if routes and not explicit_primary:
        routes[0] = replace(routes[0], primary=True)
    return tuple(routes)


def _optional_text(value: Any) -> str:
    return "" if value is None else str(value)


def _boolean(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    raise ValueError(f"gateway config {name} must be boolean")
