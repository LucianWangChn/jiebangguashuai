from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


CONTROL_OWNERS = ("presence_policy", "agent")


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
    device_secret: str = ""
    service_id: str = "smarthome"
    property_topic: str = "sensor_data"
    contract_topic: str = "device_contract"
    command_timeout_seconds: float = 10.0
    shadow_timeout_seconds: float = 8.0
    stale_after_seconds: float = 15.0
    control_owner: str = "presence_policy"
    device_name: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "control_owner", validate_control_owner(self.control_owner))

    @classmethod
    def from_sources(cls, path: str | Path | None = None) -> "GatewayConfig":
        document: dict[str, Any] = {}
        if path is not None:
            config_path = Path(path)
            if config_path.exists():
                document = json.loads(config_path.read_text(encoding="utf-8"))
        cloud = document.get("cloud", {})
        device = document.get("device", {})
        topics = document.get("topics", {})
        runtime = document.get("runtime", {})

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
            cloud_device_id=_env(
                "GATEWAY_CLOUD_DEVICE_ID", default=str(device.get("cloud_device_id", ""))
            ),
            logical_device_id=_env(
                "GATEWAY_LOGICAL_DEVICE_ID", default=str(device.get("logical_device_id", ""))
            ),
            product_id=_env("GATEWAY_PRODUCT_ID", default=str(device.get("product_id", ""))),
            device_secret=_env("GATEWAY_DEVICE_SECRET", "IOTDA_DEVICE_SECRET"),
            service_id=str(device.get("service_id", "smarthome")),
            property_topic=str(topics.get("properties", "sensor_data")),
            contract_topic=str(topics.get("contract", "device_contract")),
            command_timeout_seconds=float(runtime.get("command_timeout_seconds", 10)),
            shadow_timeout_seconds=float(runtime.get("shadow_timeout_seconds", 8)),
            stale_after_seconds=float(runtime.get("stale_after_seconds", 15)),
            control_owner=_env(
                "GATEWAY_CONTROL_OWNER",
                default=str(runtime.get("control_owner", "presence_policy")),
            ),
            device_name=_env(
                "GATEWAY_DEVICE_NAME", default=str(device.get("name", ""))
            ),
        )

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
        self._require("cloud_device_id", "logical_device_id", "product_id")

    def require_mqtt(self) -> None:
        self._require("app_broker", "app_access_key", "app_access_code", "instance_id")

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
            "device_secret",
        ):
            result[name] = "[SET]" if result[name] else "[MISSING]"
        return result
