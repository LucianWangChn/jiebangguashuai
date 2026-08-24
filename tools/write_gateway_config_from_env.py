from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = REPO_ROOT / ".local" / "gateway" / "config.json"


def _env(*names: str, default: str = "") -> str:
    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return default


def _load_project(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _device_from_book(project: dict[str, Any], target_device: str) -> dict[str, str]:
    for item in project.get("physical_devices", []):
        if not isinstance(item, dict):
            continue
        if str(item.get("logical_device_id", "")).strip() != target_device:
            continue
        return {
            "cloud_device_id": str(item.get("cloud_device_id", "")).strip(),
            "product_id": str(item.get("product_id", "")).strip(),
            "service_id": _env(
                "GATEWAY_SERVICE_ID",
                "IOTDA_SMARTHOME_AGENT_SERVICE_ID",
                default="smarthome",
            ),
        }
    return {}


def build_config(project: dict[str, Any], target_device: str) -> dict[str, Any]:
    device = _device_from_book(project, target_device)
    cloud_device_id = _env(
        "GATEWAY_CLOUD_DEVICE_ID",
        "IOTDA_SMART_LIGHT_DEVICE_ID",
        "IOTDA_SMARTHOME_DEVICE_ID",
        default=device.get("cloud_device_id", ""),
    )
    product_id = _env(
        "GATEWAY_PRODUCT_ID",
        "IOTDA_SMARTHOME_AGENT_PRODUCT_ID",
        default=device.get("product_id", ""),
    )
    service_id = _env(
        "GATEWAY_SERVICE_ID",
        "IOTDA_SMARTHOME_AGENT_SERVICE_ID",
        default=device.get("service_id", "smarthome"),
    )
    config = {
        "cloud": {
            "endpoint": _env("HUAWEICLOUD_IOTDA_ENDPOINT", "IOTDA_ENDPOINT"),
            "project_id": _env("HUAWEICLOUD_PROJECT_ID", "PROJECT_ID"),
            "iam_endpoint": _env(
                "HUAWEICLOUD_IAM_ENDPOINT",
                "IAM_ENDPOINT",
                default="https://iam.myhuaweicloud.com",
            ),
            "instance_id": _env("IOTDA_INSTANCE_ID"),
        },
        "devices": [
            {
                "primary": True,
                "cloud_device_id": cloud_device_id,
                "logical_device_id": target_device,
                "product_id": product_id,
                "service_id": service_id,
                "schema_version": "0.1-rc1",
                "property_topic": "sensor_data",
                "contract_topic": "device_contract",
                "command_enabled": True,
            }
        ],
        "topics": {
            "properties": "sensor_data",
            "contract": "device_contract",
        },
        "runtime": {
            "command_timeout_seconds": 10,
            "shadow_timeout_seconds": 8,
            "stale_after_seconds": 15,
            "control_owner": "presence_policy",
        },
    }
    missing = []
    if not config["cloud"]["endpoint"]:
        missing.append("HUAWEICLOUD_IOTDA_ENDPOINT")
    if not config["cloud"]["project_id"]:
        missing.append("HUAWEICLOUD_PROJECT_ID")
    if not config["cloud"]["instance_id"]:
        missing.append("IOTDA_INSTANCE_ID")
    if not cloud_device_id:
        missing.append("cloud_device_id")
    if not product_id:
        missing.append("product_id")
    if missing:
        raise ValueError("missing gateway config inputs: " + ", ".join(missing))
    return config


def write_config(config: dict[str, Any], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Write ignored Gateway config from injected Huawei env and book state"
    )
    parser.add_argument("--target-device", default="room_node_01")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()
    try:
        config = build_config(
            _load_project(REPO_ROOT / "book" / "project.json"),
            args.target_device,
        )
        output = Path(args.output)
        write_config(config, output)
    except ValueError as exc:
        print(f"GATEWAY_CONFIG_FAILED {exc}")
        return 2
    print(
        "GATEWAY_CONFIG_WRITTEN "
        f"path={output.relative_to(REPO_ROOT).as_posix()} "
        f"target={args.target_device} "
        "secrets=env_only"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
