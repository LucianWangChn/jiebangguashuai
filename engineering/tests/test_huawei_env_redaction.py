from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from tools.run_with_huawei_env import load_environment, redact, secret_markers


REPO_ROOT = Path(__file__).resolve().parents[2]


class HuaweiEnvRedactionTests(unittest.TestCase):
    def test_load_environment_maps_user_key_to_codearts_cli_by_default(self) -> None:
        with tempfile.TemporaryDirectory(prefix="huawei-env-load-") as directory:
            root = Path(directory)
            (root / "HTTP连接信息.txt").write_text(
                "\n".join(
                    [
                        "接入地址: example.iotda.cn-north-4.myhuaweicloud.com",
                        "IAM账号名: domain",
                        "IAM用户名: user",
                        "IAM密码: secret-password",
                    ]
                ),
                encoding="utf-8",
            )
            (root / "MQTT连接信息.txt").write_text(
                "iInstanceId: instance-id\n",
                encoding="utf-8",
            )
            (root / "项目ID.txt").write_text(
                "所属区域: cn-north-4\n项目ID: project-id\n",
                encoding="utf-8",
            )
            (root / "用户key.csv").write_text(
                "Access Key Id,Secret Access Key\nsecret-ak,secret-sk\n",
                encoding="utf-8",
            )

            env = load_environment(root)

        self.assertEqual(env["CODEARTS_CLI_AK"], "secret-ak")
        self.assertEqual(env["CODEARTS_CLI_SK"], "secret-sk")
        self.assertEqual(env["HUAWEI_CREDENTIALS_INJECTED"], "1")

    def test_load_environment_hides_credential_dir_from_child_environment(self) -> None:
        with tempfile.TemporaryDirectory(prefix="huawei-env-load-") as directory:
            root = Path(directory)
            (root / "HTTP连接信息.txt").write_text(
                "\n".join(
                    [
                        "接入地址: example.iotda.cn-north-4.myhuaweicloud.com",
                        "IAM账号名: domain",
                        "IAM用户名: user",
                        "IAM密码: secret-password",
                    ]
                ),
                encoding="utf-8",
            )
            (root / "MQTT连接信息.txt").write_text(
                "iInstanceId: instance-id\naccess_key: app-key\naccess_code: app-code\n",
                encoding="utf-8",
            )
            (root / "项目ID.txt").write_text("项目ID: project-id\n", encoding="utf-8")
            (root / "用户key.csv").write_text(
                "Access Key Id,Secret Access Key\nsecret-ak,secret-sk\n",
                encoding="utf-8",
            )

            with mock.patch.dict(
                "os.environ",
                {
                    "HUAWEI_CREDENTIAL_DIR": str(root),
                    "IOTDA_SMART_LIGHT_DEVICE_SECRET": "unrelated-secret",
                },
                clear=False,
            ):
                env = load_environment(root)

        self.assertNotIn("HUAWEI_CREDENTIAL_DIR", env)
        self.assertNotIn("IOTDA_SMART_LIGHT_DEVICE_SECRET", env)
        self.assertEqual(env["HUAWEI_CREDENTIALS_INJECTED"], "1")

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

    def test_redact_covers_generic_secret_shapes_not_loaded_from_env(self) -> None:
        output = redact(
            "external sk-abcdefghijklmnopqrstuvwxyz012345 token=plain-token api_key=plain-api-key",
            {},
        )

        self.assertNotIn("sk-abcdefghijklmnopqrstuvwxyz012345", output)
        self.assertNotIn("plain-token", output)
        self.assertNotIn("plain-api-key", output)
        self.assertIn("[REDACTED:GENERIC_SK]", output)
        self.assertIn("token=[REDACTED:GENERIC_SECRET]", output)
        self.assertIn("api_key=[REDACTED:GENERIC_SECRET]", output)

    def test_wrapper_redacts_streamed_unicode_child_output(self) -> None:
        with tempfile.TemporaryDirectory(prefix="huawei-env-redaction-") as directory:
            root = Path(directory)
            (root / "HTTP连接信息.txt").write_text(
                "\n".join(
                    [
                        "接入地址: example.iotda.cn-north-4.myhuaweicloud.com",
                        "IAM账号名: domain",
                        "IAM用户名: user",
                        "IAM密码: secret-password",
                    ]
                ),
                encoding="utf-8",
            )
            (root / "MQTT连接信息.txt").write_text(
                "\n".join(
                    [
                        "iInstanceId: instance-id",
                        "access_key: secret-key",
                        "access_code: secret-code",
                    ]
                ),
                encoding="utf-8",
            )
            (root / "项目ID.txt").write_text(
                "所属区域: cn-north-4\n项目ID: project-id\n",
                encoding="utf-8",
            )
            (root / "用户key.csv").write_text(
                "Access Key Id,Secret Access Key\nsecret-ak,secret-sk\n",
                encoding="utf-8",
            )

            completed = subprocess.run(
                [
                    sys.executable,
                    "tools/run_with_huawei_env.py",
                    "--cred-dir",
                    str(root),
                    "--",
                    sys.executable,
                    "-c",
                    "print('secret-key secret-code secret-sk ↔ ok')",
                ],
                cwd=REPO_ROOT,
                text=True,
                encoding="utf-8",
                errors="replace",
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )

        self.assertEqual(completed.returncode, 0, completed.stdout)
        self.assertNotIn("secret-key", completed.stdout)
        self.assertNotIn("secret-code", completed.stdout)
        self.assertNotIn("secret-sk", completed.stdout)
        self.assertIn("↔ ok", completed.stdout)


if __name__ == "__main__":
    unittest.main()
