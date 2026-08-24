from __future__ import annotations

import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import Mock, patch

from iot_gateway.cli import build_parser, main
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
        config = _config(
            iam_password="iam-secret",
            app_access_code="mqtt-secret",
            device_secret="device-secret",
        )
        redacted = config.redacted()
        self.assertNotIn("iam-secret", redacted.values())
        self.assertNotIn("mqtt-secret", redacted.values())
        self.assertNotIn("device-secret", redacted.values())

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

    def test_control_owner_defaults_to_presence_policy(self) -> None:
        self.assertEqual(_config().control_owner, "presence_policy")

    def test_control_owner_loads_from_config_and_environment_override(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config.json"
            path.write_text(
                json.dumps({"runtime": {"control_owner": "agent"}}),
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=True):
                from_file = GatewayConfig.from_sources(path)
            with patch.dict(
                os.environ, {"GATEWAY_CONTROL_OWNER": "presence_policy"}, clear=True
            ):
                from_environment = GatewayConfig.from_sources(path)

        self.assertEqual(from_file.control_owner, "agent")
        self.assertEqual(from_environment.control_owner, "presence_policy")

    def test_device_secret_loads_only_from_environment(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config.json"
            path.write_text(
                json.dumps({"device": {"device_secret": "must-not-load"}}),
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=True):
                from_file = GatewayConfig.from_sources(path)
            with patch.dict(
                os.environ, {"GATEWAY_DEVICE_SECRET": "from-env"}, clear=True
            ):
                from_environment = GatewayConfig.from_sources(path)

        self.assertEqual(from_file.device_secret, "")
        self.assertEqual(from_environment.device_secret, "from-env")

    def test_invalid_control_owner_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "invalid control_owner"):
            _config(control_owner="shared")

    def test_serve_cli_strictly_validates_control_owner(self) -> None:
        args = build_parser().parse_args(["serve", "--control-owner", "agent"])
        self.assertEqual(args.control_owner, "agent")
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            build_parser().parse_args(["serve", "--control-owner", "shared"])

    def test_agent_control_owner_rejects_no_restore_auto(self) -> None:
        with (
            patch("iot_gateway.cli.GatewayConfig.from_sources", return_value=_config()),
            patch("iot_gateway.cli._serve") as serve,
            patch("iot_gateway.cli._emit"),
        ):
            result = main(
                ["serve", "--control-owner", "agent", "--no-restore-auto"]
            )
        self.assertEqual(result, 1)
        serve.assert_not_called()

    def test_serve_returns_nonzero_on_restore_failure_and_still_cleans_runtime(self) -> None:
        runtime = Mock()
        runtime.stop_event = threading.Event()
        runtime.stop_event.set()
        runtime.stop.side_effect = RuntimeError("AUTO restoration was not confirmed")
        api = Mock()
        api.address = ("127.0.0.1", 8787)
        api.stop.side_effect = OSError("HTTP shutdown failed")

        with (
            patch(
                "iot_gateway.cli.GatewayConfig.from_sources", return_value=_config()
            ),
            patch("iot_gateway.cli._components", return_value=(Mock(), Mock(), Mock())),
            patch("iot_gateway.cli.GatewayRuntime", return_value=runtime),
            patch("iot_gateway.cli.GatewayApiServer", return_value=api),
            patch("iot_gateway.cli._emit"),
        ):
            result = main(["serve"])

        self.assertEqual(result, 1)
        api.stop.assert_called_once_with()
        runtime.stop.assert_called_once_with(restore_auto=True)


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
        "device_secret": "device-secret",
    }
    values.update(overrides)
    return GatewayConfig(**values)  # type: ignore[arg-type]
