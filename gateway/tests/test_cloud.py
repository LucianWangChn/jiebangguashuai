from __future__ import annotations

import unittest

from iot_gateway.cloud import build_product_update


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
