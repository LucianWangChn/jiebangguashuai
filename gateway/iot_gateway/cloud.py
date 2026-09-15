from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

from .config import GatewayConfig
from .iotda import IoTDAError, IoTDAClient


RULE_NAME = "jbg_device_contract_v1"


def load_capability_patch(path: str | Path) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict) or not isinstance(value.get("service"), dict):
        raise ValueError("capability patch must contain a service object")
    return value


def build_product_update(
    current: dict[str, Any], capability_patch: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    product = copy.deepcopy(current)
    patch_service = capability_patch["service"]
    service_id = str(patch_service["service_id"])
    services = product.setdefault("service_capabilities", [])
    service = next(
        (item for item in services if isinstance(item, dict) and item.get("service_id") == service_id),
        None,
    )
    if service is None:
        service = {
            "service_id": service_id,
            "service_type": str(patch_service.get("service_type", service_id)),
            "properties": [],
            "commands": [],
        }
        services.append(service)

    changes: list[str] = []
    management = capability_patch.get("management")
    exact = isinstance(management, dict) and management.get("service_model") == "exact"
    if exact:
        service["properties"] = _exact_named(
            service.get("properties", []),
            patch_service.get("properties", []),
            "property_name",
            changes,
            "property",
        )
        service["commands"] = _exact_named(
            service.get("commands", []),
            patch_service.get("commands", []),
            "command_name",
            changes,
            "command",
        )
    else:
        _merge_named(
            service.setdefault("properties", []),
            patch_service.get("properties", []),
            "property_name",
            changes,
            "property",
        )
        _merge_commands(
            service.setdefault("commands", []), patch_service.get("commands", []), changes
        )

    allowed = (
        "app_id",
        "name",
        "device_type",
        "protocol_type",
        "data_format",
        "service_capabilities",
        "manufacturer_name",
        "industry",
        "description",
    )
    update = {key: product[key] for key in allowed if product.get(key) is not None}
    return update, changes


def ensure_cloud_configuration(
    client: IoTDAClient,
    config: GatewayConfig,
    capability_patch: dict[str, Any],
    apply: bool,
) -> dict[str, Any]:
    current = client.get_product(config.product_id)
    update, model_changes = build_product_update(current, capability_patch)
    model_applied = False
    if apply and model_changes:
        client.update_product(config.product_id, update)
        model_applied = True

    rules = client.list_routing_rules()
    rule = next((item for item in rules if item.get("rule_name") == RULE_NAME), None)
    rule_created = False
    action_created = False
    if apply and rule is None:
        rule = client.create_routing_rule(
            {
                "rule_name": RULE_NAME,
                "description": "Forward WS63 Device Contract messages to the Gateway",
                "subject": {"resource": "device.message", "event": "report"},
                "app_type": "GLOBAL",
            }
        )
        rule_created = True

    actions: list[dict[str, Any]] = []
    if rule is not None and rule.get("rule_id"):
        actions = client.list_rule_actions(str(rule["rule_id"]))
        action = next(
            (
                item
                for item in actions
                if item.get("channel") == "MQTT_FORWARDING"
                and _mqtt_topic(item) == config.contract_topic
            ),
            None,
        )
        if apply and action is None:
            client.create_rule_action(
                {
                    "rule_id": str(rule["rule_id"]),
                    "channel": "MQTT_FORWARDING",
                    "channel_detail": {"mqtt_forwarding": {"topic": config.contract_topic}},
                }
            )
            action_created = True
        if apply and not bool(rule.get("active")):
            client.change_rule_status(str(rule["rule_id"]), True)

    return {
        "product_id": config.product_id,
        "model_changes": model_changes,
        "model_applied": model_applied,
        "routing_rule": {
            "name": RULE_NAME,
            "exists": rule is not None,
            "created": rule_created,
            "active": bool(rule and (rule.get("active") or apply)),
            "action_created": action_created,
            "topic": config.contract_topic,
        },
        "apply": apply,
    }


def _device_secret(config: GatewayConfig) -> str:
    configured = str(getattr(config, "device_secret", "") or "").strip()
    if configured:
        return configured
    return (
        os.getenv("GATEWAY_DEVICE_SECRET", "").strip()
        or os.getenv("IOTDA_DEVICE_SECRET", "").strip()
    )


def build_device_registration_payload(
    config: GatewayConfig, device_name: str
) -> dict[str, Any]:
    secret = _device_secret(config)
    if not secret:
        raise ValueError("missing gateway configuration: GATEWAY_DEVICE_SECRET/IOTDA_DEVICE_SECRET")
    return {
        "node_id": device_name,
        "device_name": device_name,
        "device_id": config.cloud_device_id,
        "product_id": config.product_id,
        "node_type": "NORMAL",
        "auth_info": {
            "auth_type": "SECRET",
            "secure_access": True,
            "secret": secret,
            "timeout": 0,
        },
        "description": f"Registered by gateway for {config.logical_device_id}",
    }


def _device_name(device: dict[str, Any] | None) -> str:
    if device is None:
        return ""
    return str(device.get("device_name") or device.get("name") or "")


def diff_device_registration(
    current: dict[str, Any] | None, config: GatewayConfig, device_name: str
) -> list[str]:
    changes: list[str] = []
    if current is None:
        changes.append(f"create device {config.cloud_device_id} named {device_name}")
        return changes
    current_name = _device_name(current)
    if current_name != device_name:
        changes.append(
            f"update device_name from {current_name!r} to {device_name!r}"
        )
    if str(current.get("product_id", "")) != config.product_id:
        changes.append(
            f"product_id mismatch: current={current.get('product_id')!r}, expected={config.product_id!r}"
        )
    return changes


def ensure_device_registration(
    client: IoTDAClient,
    config: GatewayConfig,
    device_name: str,
    apply: bool,
) -> dict[str, Any]:
    current: dict[str, Any] | None = None
    try:
        current = client.get_device(config.cloud_device_id)
    except IoTDAError as exc:
        if exc.status == 404:
            current = None
        else:
            raise

    changes = diff_device_registration(current, config, device_name)
    created = False
    updated = False
    if apply and changes:
        if current is None:
            client.create_device(
                build_device_registration_payload(config, device_name)
            )
            created = True
        else:
            update_body: dict[str, Any] = {}
            if str(current.get("product_id", "")) != config.product_id:
                raise ValueError(
                    "registered device product_id does not match Gateway config"
                )
            if _device_name(current) != device_name:
                update_body["device_name"] = device_name
            if update_body:
                client.update_device(config.cloud_device_id, update_body)
                updated = True

    readback: dict[str, Any] = {}
    readback_ok = False
    if apply:
        try:
            readback = client.get_device(config.cloud_device_id)
            readback_ok = (
                _device_name(readback) == device_name
                and str(readback.get("product_id", "")) == config.product_id
            )
        except IoTDAError:
            readback_ok = False

    return {
        "device_id": config.cloud_device_id,
        "device_name": device_name,
        "product_id": config.product_id,
        "exists_before": current is not None,
        "changes": changes,
        "created": created,
        "updated": updated,
        "readback": {
            "ok": readback_ok,
            "device_id": readback.get("device_id"),
            "device_name": _device_name(readback) or None,
            "product_id": readback.get("product_id"),
            "status": readback.get("status"),
        },
        "apply": apply,
    }


def _merge_named(
    current: list[dict[str, Any]],
    additions: list[dict[str, Any]],
    key: str,
    changes: list[str],
    kind: str,
) -> None:
    existing = {str(item.get(key)): item for item in current if isinstance(item, dict)}
    for addition in additions:
        name = str(addition[key])
        if name not in existing:
            current.append(copy.deepcopy(addition))
            changes.append(f"add {kind} {name}")


def _merge_commands(
    current: list[dict[str, Any]], additions: list[dict[str, Any]], changes: list[str]
) -> None:
    existing = {
        str(item.get("command_name")): item for item in current if isinstance(item, dict)
    }
    for addition in additions:
        name = str(addition["command_name"])
        command = existing.get(name)
        if command is None:
            current.append(copy.deepcopy(addition))
            changes.append(f"add command {name}")
            continue
        _merge_named(
            command.setdefault("paras", []),
            addition.get("paras", []),
            "para_name",
            changes,
            f"command parameter {name}",
        )


def _exact_named(
    current: list[dict[str, Any]],
    desired: list[dict[str, Any]],
    key: str,
    changes: list[str],
    kind: str,
) -> list[dict[str, Any]]:
    current_by_name = {
        str(item.get(key)): item for item in current if isinstance(item, dict)
    }
    desired_by_name = {
        str(item.get(key)): item for item in desired if isinstance(item, dict)
    }
    for name, definition in desired_by_name.items():
        existing = current_by_name.get(name)
        if existing is None:
            changes.append(f"add {kind} {name}")
        elif not _contains_definition(existing, definition):
            changes.append(f"update {kind} {name}")
    for name in current_by_name.keys() - desired_by_name.keys():
        changes.append(f"remove {kind} {name}")
    return copy.deepcopy(desired)


def _contains_definition(current: Any, desired: Any) -> bool:
    if isinstance(desired, dict):
        return isinstance(current, dict) and all(
            key in current and _contains_definition(current[key], value)
            for key, value in desired.items()
        )
    if isinstance(desired, list):
        if not isinstance(current, list) or len(current) != len(desired):
            return False
        return all(
            any(_contains_definition(candidate, item) for candidate in current)
            for item in desired
        )
    return current == desired


def _mqtt_topic(action: dict[str, Any]) -> str:
    detail = action.get("channel_detail")
    if not isinstance(detail, dict):
        return ""
    forwarding = detail.get("mqtt_forwarding")
    return str(forwarding.get("topic", "")) if isinstance(forwarding, dict) else ""
