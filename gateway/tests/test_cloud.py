from __future__ import annotations

import unittest
from unittest.mock import Mock

from iot_gateway.cloud import (
    build_device_registration_payload,
    build_product_update,
    diff_device_registration,
    ensure_device_registration,
)
from iot_gateway.config import GatewayConfig
from iot_gateway.iotda import IoTDAError


class ProductMergeTests(unittest.TestCase):
    def test_adds_ws63_fields_without_removing_legacy_model(self) -> None:
        current = {
            "app_id": "app",
            "name": "SmartHome_Agent",
            "device_type": "SmartHome_Agent",
            "protocol_type": "MQTT",
            "data_format": "json",
            "service_capabilities": [
                {
                    "service_id": "smarthome",
                    "service_type": "smarthome",
                    "properties": [{"property_name": "brightness", "data_type": "int"}],
                    "commands": [
                        {
                            "command_name": "set_light",
                            "paras": [{"para_name": "brightness", "data_type": "int"}],
                        },
                        {"command_name": "set_ac", "paras": []},
                    ],
                }
            ],
        }
        patch = {
            "service": {
                "service_id": "smarthome",
                "properties": [
                    {"property_name": "power", "data_type": "string"},
                    {"property_name": "presence", "data_type": "boolean"},
                ],
                "commands": [
                    {
                        "command_name": "set_light",
                        "paras": [{"para_name": "power", "data_type": "string"}],
                    },
                    {"command_name": "set_control_mode", "paras": []},
                ],
            }
        }
        update, changes = build_product_update(current, patch)
        service = update["service_capabilities"][0]
        properties = {item["property_name"] for item in service["properties"]}
        commands = {item["command_name"]: item for item in service["commands"]}
        set_light_paras = {item["para_name"] for item in commands["set_light"]["paras"]}
        self.assertEqual(properties, {"brightness", "power", "presence"})
        self.assertIn("set_ac", commands)
        self.assertIn("set_control_mode", commands)
        self.assertEqual(set_light_paras, {"brightness", "power"})
        self.assertTrue(changes)

    def test_is_idempotent_after_patch_is_present(self) -> None:
        current = {
            "name": "p",
            "device_type": "p",
            "protocol_type": "MQTT",
            "data_format": "json",
            "service_capabilities": [
                {
                    "service_id": "smarthome",
                    "properties": [{"property_name": "power"}],
                    "commands": [
                        {"command_name": "set_light", "paras": [{"para_name": "power"}]}
                    ],
                }
            ],
        }
        patch = {
            "service": {
                "service_id": "smarthome",
                "properties": [{"property_name": "power"}],
                "commands": [
                    {"command_name": "set_light", "paras": [{"para_name": "power"}]}
                ],
            }
        }
        _update, changes = build_product_update(current, patch)
        self.assertEqual(changes, [])

    def test_exact_model_removes_course_fields_and_command_parameters(self) -> None:
        current = {
            "name": "p",
            "device_type": "p",
            "protocol_type": "MQTT",
            "data_format": "json",
            "service_capabilities": [
                {
                    "service_id": "smarthome",
                    "properties": [
                        {"property_name": "brightness", "data_type": "int"},
                        {"property_name": "power", "data_type": "string"},
                    ],
                    "commands": [
                        {
                            "command_name": "set_light",
                            "paras": [
                                {"para_name": "brightness", "data_type": "int"},
                                {"para_name": "power", "data_type": "string"},
                            ],
                        },
                        {"command_name": "set_ac", "paras": []},
                    ],
                }
            ],
        }
        patch = {
            "management": {"service_model": "exact"},
            "service": {
                "service_id": "smarthome",
                "properties": [{"property_name": "power", "data_type": "string"}],
                "commands": [
                    {
                        "command_name": "set_light",
                        "paras": [{"para_name": "power", "data_type": "string"}],
                    }
                ],
            },
        }
        update, changes = build_product_update(current, patch)
        service = update["service_capabilities"][0]
        self.assertEqual(
            [item["property_name"] for item in service["properties"]], ["power"]
        )
        self.assertEqual(
            [item["command_name"] for item in service["commands"]], ["set_light"]
        )
        self.assertEqual(
            [item["para_name"] for item in service["commands"][0]["paras"]], ["power"]
        )
        self.assertIn("remove property brightness", changes)
        self.assertIn("remove command set_ac", changes)
        self.assertIn("update command set_light", changes)

    def test_exact_model_ignores_iotda_default_fields_when_unchanged(self) -> None:
        current = {
            "name": "p",
            "device_type": "p",
            "protocol_type": "MQTT",
            "data_format": "json",
            "service_capabilities": [
                {
                    "service_id": "smarthome",
                    "properties": [
                        {
                            "property_name": "power",
                            "data_type": "string",
                            "required": False,
                            "min": None,
                        }
                    ],
                    "commands": [],
                }
            ],
        }
        patch = {
            "management": {"service_model": "exact"},
            "service": {
                "service_id": "smarthome",
                "properties": [
                    {"property_name": "power", "data_type": "string", "required": False}
                ],
                "commands": [],
            },
        }
        _update, changes = build_product_update(current, patch)
        self.assertEqual(changes, [])


def _config(**overrides: object) -> GatewayConfig:
    values = {
        "endpoint": "https://example.invalid",
        "project_id": "project",
        "iam_endpoint": "https://iam.invalid",
        "iam_domain": "domain",
        "iam_user": "user",
        "iam_password": "password",
        "instance_id": "instance",
        "app_broker": "broker.invalid",
        "app_access_key": "key",
        "app_access_code": "code",
        "cloud_device_id": "cloud-device-1",
        "logical_device_id": "room_node_01",
        "product_id": "product-1",
        "device_secret": "device-secret",
        "device_name": "SmartLight_01",
    }
    values.update(overrides)
    return GatewayConfig(**values)  # type: ignore[arg-type]


class DeviceRegistrationPayloadTests(unittest.TestCase):
    def test_payload_uses_iotda_device_create_fields_and_external_secret(self) -> None:
        config = _config()
        payload = build_device_registration_payload(config, "SmartLight_01")
        self.assertEqual(payload["node_id"], "SmartLight_01")
        self.assertEqual(payload["device_name"], "SmartLight_01")
        self.assertEqual(payload["device_id"], "cloud-device-1")
        self.assertEqual(payload["product_id"], "product-1")
        self.assertEqual(payload["node_type"], "NORMAL")
        self.assertEqual(payload["auth_info"]["auth_type"], "SECRET")
        self.assertTrue(payload["auth_info"]["secure_access"])
        self.assertEqual(payload["auth_info"]["secret"], "device-secret")
        self.assertEqual(payload["auth_info"]["timeout"], 0)
        self.assertNotIn("name", payload)
        self.assertNotIn("auth_type", payload)

    def test_payload_requires_device_secret_for_create_path(self) -> None:
        config = _config(device_secret="")
        with self.assertRaisesRegex(ValueError, "device_secret"):
            build_device_registration_payload(config, "SmartLight_01")


class DeviceRegistrationDiffTests(unittest.TestCase):
    def test_diff_reports_create_when_device_missing(self) -> None:
        config = _config()
        changes = diff_device_registration(None, config, "SmartLight_01")
        self.assertEqual(len(changes), 1)
        self.assertIn("create device cloud-device-1", changes[0])

    def test_diff_empty_when_device_matches(self) -> None:
        config = _config()
        current = {"device_name": "SmartLight_01", "product_id": "product-1"}
        changes = diff_device_registration(current, config, "SmartLight_01")
        self.assertEqual(changes, [])

    def test_diff_reports_name_mismatch(self) -> None:
        config = _config()
        current = {"device_name": "OldName", "product_id": "product-1"}
        changes = diff_device_registration(current, config, "SmartLight_01")
        self.assertTrue(any("update device_name" in c for c in changes))
        self.assertEqual(len(changes), 1)

    def test_diff_reports_product_mismatch(self) -> None:
        config = _config()
        current = {"device_name": "SmartLight_01", "product_id": "old-product"}
        changes = diff_device_registration(current, config, "SmartLight_01")
        self.assertTrue(any("product_id mismatch" in c for c in changes))
        self.assertEqual(len(changes), 1)


class EnsureDeviceRegistrationTests(unittest.TestCase):
    def test_creates_missing_device_when_apply(self) -> None:
        client = Mock()
        client.get_device.side_effect = [
            IoTDAError("not found", status=404),
            {
                "device_id": "cloud-device-1",
                "device_name": "SmartLight_01",
                "product_id": "product-1",
                "status": "UNACTIVE",
            },
        ]
        client.create_device.return_value = {"device_id": "cloud-device-1"}
        config = _config()
        result = ensure_device_registration(client, config, "SmartLight_01", apply=True)
        self.assertTrue(result["created"])
        self.assertFalse(result["updated"])
        self.assertFalse(result["exists_before"])
        self.assertTrue(result["changes"])
        client.create_device.assert_called_once()
        payload = client.create_device.call_args.args[0]
        self.assertEqual(payload["node_id"], "SmartLight_01")
        self.assertEqual(payload["auth_info"]["secret"], "device-secret")
        self.assertTrue(result["readback"]["ok"])

    def test_updates_mismatched_name_when_apply(self) -> None:
        client = Mock()
        client.get_device.return_value = {
            "device_id": "cloud-device-1",
            "device_name": "OldName",
            "product_id": "product-1",
            "status": "ONLINE",
        }
        config = _config()
        result = ensure_device_registration(client, config, "SmartLight_01", apply=True)
        self.assertFalse(result["created"])
        self.assertTrue(result["updated"])
        client.update_device.assert_called_once_with(
            "cloud-device-1", {"device_name": "SmartLight_01"}
        )

    def test_rejects_mismatched_product_when_apply(self) -> None:
        client = Mock()
        client.get_device.return_value = {
            "device_id": "cloud-device-1",
            "device_name": "SmartLight_01",
            "product_id": "old-product",
            "status": "ONLINE",
        }
        config = _config()
        with self.assertRaisesRegex(ValueError, "product_id"):
            ensure_device_registration(client, config, "SmartLight_01", apply=True)
        client.update_device.assert_not_called()

    def test_no_op_when_device_matches(self) -> None:
        client = Mock()
        client.get_device.return_value = {
            "device_id": "cloud-device-1",
            "device_name": "SmartLight_01",
            "product_id": "product-1",
            "status": "ONLINE",
        }
        config = _config()
        result = ensure_device_registration(client, config, "SmartLight_01", apply=True)
        self.assertFalse(result["created"])
        self.assertFalse(result["updated"])
        self.assertEqual(result["changes"], [])
        client.create_device.assert_not_called()
        client.update_device.assert_not_called()

    def test_plan_mode_does_not_mutate(self) -> None:
        client = Mock()
        client.get_device.side_effect = IoTDAError("not found", status=404)
        config = _config()
        result = ensure_device_registration(client, config, "SmartLight_01", apply=False)
        self.assertTrue(result["changes"])
        self.assertFalse(result["created"])
        self.assertFalse(result["updated"])
        client.create_device.assert_not_called()
        client.update_device.assert_not_called()

    def test_raises_on_non_404_inventory_error(self) -> None:
        client = Mock()
        client.get_device.side_effect = IoTDAError("forbidden", status=403)
        config = _config()
        with self.assertRaises(IoTDAError):
            ensure_device_registration(client, config, "SmartLight_01", apply=False)
