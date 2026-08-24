from __future__ import annotations

import sys
import tempfile
import unittest
import os
from pathlib import Path
from unittest import mock

from tools.run_gateway_cloud_checks import REPO_ROOT, _run
from tools.write_gateway_config_from_env import build_config


class GatewayConfigWriterTests(unittest.TestCase):
    def test_build_config_uses_book_mapping_and_injected_env_without_secrets(self) -> None:
        project = {
            "physical_devices": [
                {
                    "logical_device_id": "room_node_01",
                    "cloud_device_id": "cloud-room",
                    "product_id": "product-room",
                }
            ]
        }
        env = {
            "HUAWEICLOUD_IOTDA_ENDPOINT": "https://iotda.example",
            "HUAWEICLOUD_PROJECT_ID": "project-id",
            "IOTDA_INSTANCE_ID": "instance-id",
            "HUAWEICLOUD_IAM_PASSWORD": "secret-password",
            "IOTDA_APP_ACCESS_CODE": "secret-code",
        }

        with mock.patch.dict("os.environ", env, clear=True):
            config = build_config(project, "room_node_01")

        self.assertEqual(config["cloud"]["endpoint"], "https://iotda.example")
        self.assertEqual(config["devices"][0]["cloud_device_id"], "cloud-room")
        self.assertEqual(config["devices"][0]["product_id"], "product-room")
        encoded = str(config)
        self.assertNotIn("secret-password", encoded)
        self.assertNotIn("secret-code", encoded)

    def test_build_config_requires_cloud_and_device_identity(self) -> None:
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(ValueError, "missing gateway config inputs"):
                build_config({"physical_devices": []}, "room_node_01")

    def test_gateway_check_runner_captures_utf8_child_output_on_windows(self) -> None:
        local_root = REPO_ROOT / ".local"
        local_root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="gateway-checks-", dir=local_root) as directory:
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            result = _run(
                "unicode-child",
                [sys.executable, "-c", "print('sensor status -> 温湿度 ok')"],
                Path(directory),
                env,
            )
            log = (Path(directory) / "unicode-child.log").read_text(encoding="utf-8")

        self.assertEqual(result["exit_code"], 0)
        self.assertIn("温湿度 ok", log)


if __name__ == "__main__":
    unittest.main()
