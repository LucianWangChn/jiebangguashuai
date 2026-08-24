from __future__ import annotations

import tempfile
import unittest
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
            self.assertIn("HUAWEI_CREDENTIAL_DIR", text)
            self.assertIn("./tools/run_with_huawei_env.py", text)
            self.assertIn("codearts @CodeArtsArgs", text)
            self.assertNotIn("请读取附件", text)


if __name__ == "__main__":
    unittest.main()
