from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from engineering.scripts import project_doctor


REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER = REPO_ROOT / "engineering" / "tools" / "codearts-runner.ps1"
INTERNAL = REPO_ROOT / "engineering" / "tools" / "codearts-runner" / "internal"


class CodeArtsRunnerTests(unittest.TestCase):
    def test_runner_is_portable_and_has_external_secret_boundary(self) -> None:
        text = RUNNER.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(?i)[A-Z]:\\Users\\")
        self.assertIn("CODEARTS_CLI_PATH", text)
        self.assertIn("CODEARTS_CLI_AK", text)
        self.assertIn("CODEARTS_CLI_SK", text)
        self.assertIn("Explicit -Execute is required", text)
        self.assertIn("AllowIsolatedAuto", text)
        self.assertIn("Credential values must not contain leading or trailing whitespace", text)
        self.assertNotIn("[string]$PromptFile", text)
        self.assertNotIn("[string]$AllowedBashFile", text)
        self.assertNotIn("[string[]]$Attachment", text)
        self.assertNotIn("[string]$Message", text)
        self.assertNotIn("[string]$Title", text)
        self.assertIn("status', '--porcelain=v1', '-uall", (INTERNAL / "Harness.Common.ps1").read_text(encoding="utf-8"))
        worker = (INTERNAL / "Invoke-CodeArtsWorker.ps1").read_text(encoding="utf-8")
        self.assertIn("'--sandbox'", worker)
        self.assertIn("'--auto'", worker)
        checker = (INTERNAL / "Test-CodeArtsAuditEvidence.ps1").read_text(encoding="utf-8")
        self.assertIn("task_message_received", checker)
        self.assertIn("canonical_attachments", checker)
        self.assertIn("RunnerManifestFile", checker)
        prompt = (
            REPO_ROOT
            / "engineering"
            / "templates"
            / "codearts-readonly-audit-prompt.md"
        ).read_text(encoding="utf-8")
        self.assertIn("MODE=HARNESS_AUDIT", prompt)

    def test_audit_evidence_unit_cases(self) -> None:
        pwsh = shutil.which("pwsh")
        if not pwsh:
            self.skipTest("PowerShell 7 is not installed")
        script = INTERNAL / "Test-CodeArtsAuditEvidenceUnit.ps1"
        completed = subprocess.run(
            [pwsh, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(script)],
            cwd=REPO_ROOT,
            env=os.environ.copy(),
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("CODEARTS_AUDIT_EVIDENCE_UNIT_TEST_PASS", completed.stdout)

    def test_public_runner_rejects_credential_surrounding_whitespace(self) -> None:
        pwsh = shutil.which("pwsh")
        if not pwsh:
            self.skipTest("PowerShell 7 is not installed")
        with tempfile.TemporaryDirectory() as temporary_directory:
            cli_path_fixture = Path(temporary_directory) / "codearts-path-fixture.bin"
            cli_path_fixture.write_text("path-existence-fixture-only\n", encoding="utf-8")
            environment = os.environ.copy()
            environment["CODEARTS_CLI_AK"] = " unit-test-ak"
            environment["CODEARTS_CLI_SK"] = "unit-test-sk"
            completed = subprocess.run(
                [
                    pwsh,
                    "-NoLogo",
                    "-NoProfile",
                    "-NonInteractive",
                    "-File",
                    str(RUNNER),
                    "-Execute",
                    "-CliPath",
                    str(cli_path_fixture),
                ],
                cwd=REPO_ROOT,
                env=environment,
                text=True,
                encoding="utf-8",
                errors="replace",
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
                check=False,
            )
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn(
            "Credential values must not contain leading or trailing whitespace",
            completed.stdout + completed.stderr,
        )


class CodeArtsDoctorTests(unittest.TestCase):
    def test_skill_status_requires_crlf_and_all_six_true(self) -> None:
        lines = [f"{name}=true" for name in project_doctor.EXPECTED_PROJECT_SKILLS]
        crlf = ("\r\n".join(lines) + "\r\n").encode("utf-8")
        lf_only = ("\n".join(lines) + "\n").encode("utf-8")
        unexpected = ("\r\n".join(lines + ["unexpected-skill=true"]) + "\r\n").encode("utf-8")
        extra_blank = ("\r\n".join(lines[:3] + [""] + lines[3:]) + "\r\n").encode("utf-8")
        padded = ("\r\n".join([f" {lines[0]}"] + lines[1:]) + "\r\n").encode("utf-8")

        accepted = project_doctor._parse_project_skill_status(crlf)
        rejected = project_doctor._parse_project_skill_status(lf_only)
        rejected_unexpected = project_doctor._parse_project_skill_status(unexpected)
        rejected_blank = project_doctor._parse_project_skill_status(extra_blank)
        rejected_padded = project_doctor._parse_project_skill_status(padded)

        self.assertTrue(accepted["ok"])
        self.assertEqual(accepted["line_endings"], "CRLF")
        self.assertFalse(rejected["ok"])
        self.assertFalse(rejected["format_compatible"])
        self.assertFalse(rejected_unexpected["ok"])
        self.assertEqual(rejected_unexpected["unexpected"], ["unexpected-skill"])
        self.assertFalse(rejected_blank["ok"])
        self.assertFalse(rejected_padded["ok"])

    def test_runtime_versions_credentials_and_child_environment_fail_closed(self) -> None:
        self.assertTrue(project_doctor._exact_codearts_version("26.8.8"))
        self.assertFalse(project_doctor._exact_codearts_version("126.8.80"))
        self.assertFalse(project_doctor._exact_codearts_version("26.8.8-beta"))
        self.assertEqual(project_doctor._version_major("PowerShell 7.6.4"), 7)
        self.assertIsNone(project_doctor._version_major("unknown"))
        self.assertIsNone(project_doctor._version_major("wrapper output 7.0"))

        short = project_doctor._credential_environment_status(
            {"CODEARTS_CLI_AK": "1234567", "CODEARTS_CLI_SK": "12345678"}
        )
        ready = project_doctor._credential_environment_status(
            {"CODEARTS_CLI_AK": "12345678", "CODEARTS_CLI_SK": "abcdefgh"}
        )
        padded = project_doctor._credential_environment_status(
            {"CODEARTS_CLI_AK": " 12345678", "CODEARTS_CLI_SK": "abcdefgh"}
        )
        self.assertFalse(short["ok"])
        self.assertTrue(ready["ok"])
        self.assertFalse(padded["ok"])

        sanitized = project_doctor._sanitized_child_environment(
            {"CODEARTS_CLI_AK": "secret-a", "CODEARTS_CLI_SK": "secret-b", "KEEP": "yes"}
        )
        self.assertNotIn("CODEARTS_CLI_AK", sanitized)
        self.assertNotIn("CODEARTS_CLI_SK", sanitized)
        self.assertEqual(sanitized["KEEP"], "yes")

    def test_invalid_explicit_cli_path_never_falls_back_to_path(self) -> None:
        with mock.patch.dict(
            os.environ,
            {"CODEARTS_CLI_PATH": str(REPO_ROOT / ".local" / "missing-codearts.cmd")},
            clear=False,
        ), mock.patch.object(project_doctor.shutil, "which", return_value="fallback-codearts.cmd"):
            discovered, source = project_doctor._discover_codearts_cli()
        self.assertIsNone(discovered)
        self.assertEqual(source, "CODEARTS_CLI_PATH_INVALID")

if __name__ == "__main__":
    unittest.main()
