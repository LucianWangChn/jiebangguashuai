from __future__ import annotations

import tempfile
import unittest
import subprocess
from pathlib import Path

from engineering.scripts.prepare_codearts_r1r2 import REPO_ROOT, _write_commands


class CodeArtsR1R2PrepareTests(unittest.TestCase):
    def test_generated_helper_script_is_ascii_for_windows_powershell(self) -> None:
        local_root = REPO_ROOT / ".local"
        local_root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="prepare-codearts-", dir=local_root) as directory:
            run_dir = Path(directory)
            prompt_path = run_dir / "codearts_prompt.md"
            prompt_path.write_text("# prompt\n", encoding="utf-8")
            commands_path = run_dir / "run_codearts.ps1"

            _write_commands(commands_path, prompt_path)

            text = commands_path.read_text(encoding="utf-8")
            text.encode("ascii")
            self.assertIn("$Instruction =", text)
            self.assertIn("$CodeArtsArgs =", text)
            self.assertIn("Get-Command codearts.cmd", text)
            self.assertIn("$CodeArtsExecutable", text)
            self.assertIn("HUAWEI_CREDENTIAL_DIR", text)
            self.assertIn("./tools/run_with_huawei_env.py", text)
            self.assertIn("& $CodeArtsExecutable @CodeArtsArgs", text)
            self.assertNotIn("请读取附件", text)

            parsed = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    (
                        "[scriptblock]::Create((Get-Content -Raw "
                        f"'{commands_path}')) | Out-Null"
                    ),
                ],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )
            self.assertEqual(parsed.returncode, 0, parsed.stdout)


if __name__ == "__main__":
    unittest.main()
