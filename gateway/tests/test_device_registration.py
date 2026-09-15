from __future__ import annotations

import os
import unittest
from unittest.mock import Mock, patch

from iot_gateway.cloud import (
    build_device_registration_payload,
    diff_device_registration,
    ensure_device_registration,
)
from iot_gateway.config import GatewayConfig
from iot_gateway.iotda import IoTDAError


def _config() -> GatewayConfig:
    return GatewayConfig(
        endpoint="https://example.invalid",
        project_id="project",
        iam_endpoint="https://iam.invalid",
        iam_domain="domain",
        iam_user="user",
        iam_password="password",
        instance_id="instance",
        app_broker="broker.invalid",
        app_access_key="key",
        app_access_code="code",
        cloud_device_id="cloud-device-1",
        logical_device_id="room_node_01",
        product_id="product-1",
    )


class DeviceRegistrationTests(unittest.TestCase):
    def test_payload_uses_external_secret(self) -> None:
        config = _config()
        with patch.dict(os.environ, {"GATEWAY_DEVICE_SECRET": "device-secret"}, clear=False):
            payload = build_device_registration_payload(config, "SmartLight_01")
        self.assertEqual(payload["node_id"], "SmartLight_01")
        self.assertEqual(payload["device_name"], "SmartLight_01")
        self.assertEqual(payload["device_id"], "cloud-device-1")
        self.assertEqual(payload["product_id"], "product-1")
        self.assertEqual(payload["auth_info"]["secret"], "device-secret")

    def test_payload_rejects_missing_secret(self) -> None:
        config = _config()
        with patch.dict(
            os.environ,
            {"GATEWAY_DEVICE_SECRET": "", "IOTDA_DEVICE_SECRET": ""},
            clear=False,
        ):
            with self.assertRaisesRegex(ValueError, "DEVICE_SECRET"):
                build_device_registration_payload(config, "SmartLight_01")

    def test_diff_reports_create_and_product_mismatch(self) -> None:
        config = _config()
        self.assertTrue(diff_device_registration(None, config, "SmartLight_01"))
        changes = diff_device_registration(
            {"device_name": "SmartLight_01", "product_id": "other"},
            config,
            "SmartLight_01",
        )
        self.assertTrue(any("product_id mismatch" in item for item in changes))

    def test_apply_creates_and_reads_back(self) -> None:
        config = _config()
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
        with patch.dict(os.environ, {"GATEWAY_DEVICE_SECRET": "device-secret"}, clear=False):
            result = ensure_device_registration(client, config, "SmartLight_01", apply=True)
        self.assertTrue(result["created"])
        self.assertTrue(result["readback"]["ok"])
        client.create_device.assert_called_once()

    def test_plan_is_read_only(self) -> None:
        config = _config()
        client = Mock()
        client.get_device.side_effect = IoTDAError("not found", status=404)
        result = ensure_device_registration(client, config, "SmartLight_01", apply=False)
        self.assertTrue(result["changes"])
        client.create_device.assert_not_called()
        client.update_device.assert_not_called()


if __name__ == "__main__":
    unittest.main()
