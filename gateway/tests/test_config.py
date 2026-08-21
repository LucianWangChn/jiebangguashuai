from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from iot_gateway.config import GatewayConfig


class GatewayConfigTests(unittest.TestCase):
    def test_derives_application_broker_from_instance_and_region(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "cloud": {
                            "endpoint": "https://example.iotda.cn-north-4.myhuaweicloud.com",
                            "instance_id": "instance-1",
                        },
                        "device": {
                            "cloud_device_id": "cloud-1",
                            "logical_device_id": "room_node_01",
                            "product_id": "product-1",
                        },
                    }
                ),
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=True):
                config = GatewayConfig.from_sources(path)
        self.assertEqual(
            config.app_broker,
            "instance-1.st1.iotda-app.cn-north-4.myhuaweicloud.com",
        )

    def test_redacted_never_returns_secret_values(self) -> None:
        config = _config(iam_password="iam-secret", app_access_code="mqtt-secret")
        redacted = config.redacted()
        self.assertNotIn("iam-secret", redacted.values())
        self.assertNotIn("mqtt-secret", redacted.values())

    def test_uses_app_hostname_from_http_endpoint_when_available(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "cloud": {
                            "endpoint": "https://broker-prefix.st1.iotda-app.cn-north-4.myhuaweicloud.com",
                            "instance_id": "uuid-instance",
                        }
                    }
                ),
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=True):
                config = GatewayConfig.from_sources(path)
        self.assertEqual(
            config.app_broker,
            "broker-prefix.st1.iotda-app.cn-north-4.myhuaweicloud.com",
        )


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
        "cloud_device_id": "cloud",
        "logical_device_id": "room_node_01",
        "product_id": "product",
    }
    values.update(overrides)
    return GatewayConfig(**values)  # type: ignore[arg-type]
