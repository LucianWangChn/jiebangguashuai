from __future__ import annotations

import unittest

from tools.run_with_huawei_env import redact, secret_markers


class HuaweiEnvRedactionTests(unittest.TestCase):
    def test_secret_markers_cover_huawei_and_codearts_values(self) -> None:
        markers = secret_markers(
            {
                "IOTDA_APP_ACCESS_KEY": "visible-key",
                "IOTDA_APP_ACCESS_CODE": "visible-code",
                "HUAWEICLOUD_IAM_PASSWORD": "visible-password",
                "CODEARTS_CLI_AK": "visible-ak",
                "CODEARTS_CLI_SK": "visible-sk",
                "HUAWEICLOUD_IOTDA_ENDPOINT": "https://example.invalid",
                "IOTDA_INSTANCE_ID": "instance-id",
            }
        )

        output = redact(
            "visible-key visible-code visible-password visible-ak visible-sk "
            "https://example.invalid instance-id",
            markers,
        )

        self.assertNotIn("visible-key", output)
        self.assertNotIn("visible-code", output)
        self.assertNotIn("visible-password", output)
        self.assertNotIn("visible-ak", output)
        self.assertNotIn("visible-sk", output)
        self.assertIn("https://example.invalid", output)
        self.assertIn("instance-id", output)


if __name__ == "__main__":
    unittest.main()
