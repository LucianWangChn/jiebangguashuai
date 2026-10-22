"""Run actual ServiceClient.ets behavior using externally installed Node/TypeScript.

Missing dependencies are explicit skips, not an imitation client or a fake pass.
This does not type-check ArkTS, build a HAP, or use platform/device networking.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import unittest


SCRIPT = Path(__file__).with_name("service_client_behavior.cjs")
ROOT = SCRIPT.parents[2]


class ServiceClientBehaviorTests(unittest.TestCase):
    def test_real_ets_http_and_deployment_behavior(self) -> None:
        node = os.environ.get("XINGSPACE_TEST_NODE") or shutil.which("node")
        if not node or not shutil.which(node):
            self.skipTest("Node unavailable; set XINGSPACE_TEST_NODE to an external node executable")
        compiler = os.environ.get("XINGSPACE_TEST_TYPESCRIPT")
        arguments = [node, str(SCRIPT)]
        if compiler:
            if not Path(compiler).is_file():
                self.skipTest("External TypeScript unavailable at XINGSPACE_TEST_TYPESCRIPT")
            arguments += ["--typescript", compiler]
        result = subprocess.run(arguments, cwd=ROOT, capture_output=True, text=True,
                                encoding="utf-8", timeout=45)
        if result.returncode == 2 and "DEPENDENCY_MISSING:" in result.stderr:
            self.skipTest("TypeScript unavailable; set XINGSPACE_TEST_TYPESCRIPT to external typescript.js")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SERVICE_CLIENT_BEHAVIOR", result.stdout)


if __name__ == "__main__":
    unittest.main()
