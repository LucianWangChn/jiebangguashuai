from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import uuid
import unittest


REPO_ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = REPO_ROOT / "engineering" / "tools" / "codearts-env-launcher.ps1"
ENV_EXAMPLE = REPO_ROOT / ".env.example"
GITIGNORE = REPO_ROOT / ".gitignore"
PWSH = shutil.which("pwsh")
ENVIRONMENT_NAMES = (
    "CODEARTS_CLI_PATH",
    "CODEARTS_CLI_AK",
    "CODEARTS_CLI_SK",
)


@unittest.skipUnless(os.name == "nt" and PWSH, "Windows and PowerShell 7 are required")
class CodeArtsEnvLauncherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.test_root = (
            REPO_ROOT
            / ".local"
            / "codearts-env-launcher-tests"
            / uuid.uuid4().hex
        )
        self.test_root.mkdir(parents=True)
        self.cli_fixture = self.test_root / "cli-path-fixture.bin"
        self.cli_fixture.write_bytes(b"path-existence-fixture-only\n")
        self.secret_file = self.test_root / "codearts.env"
        self.base_environment = os.environ.copy()
        for name in ENVIRONMENT_NAMES:
            self.base_environment.pop(name, None)

    def tearDown(self) -> None:
        shutil.rmtree(self.test_root, ignore_errors=False)

    def run_launcher(
        self,
        *arguments: str,
        environment: dict[str, str] | None = None,
        secret_file: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                str(PWSH),
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-File",
                str(LAUNCHER),
                "-RepositoryRoot",
                str(REPO_ROOT),
                "-SecretFile",
                str(self.secret_file if secret_file is None else secret_file),
                *arguments,
            ],
            cwd=REPO_ROOT,
            env=self.base_environment if environment is None else environment,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
            check=False,
        )

    def initialize_fixture(self) -> subprocess.CompletedProcess[str]:
        environment = self.base_environment.copy()
        environment.update(
            {
                "CODEARTS_CLI_PATH": str(self.cli_fixture),
                "CODEARTS_CLI_AK": "local-test-ak",
                "CODEARTS_CLI_SK": "local-test-sk",
            }
        )
        return self.run_launcher(
            "-InitializeSecretFileFromProcess",
            environment=environment,
        )

    def write_secret_records(self, records: list[str]) -> None:
        self.secret_file.write_bytes(("\r\n".join(records) + "\r\n").encode("utf-8"))

    def valid_records(self) -> list[str]:
        return [
            f"CODEARTS_CLI_PATH={self.cli_fixture}",
            "CODEARTS_CLI_AK=local-test-ak",
            "CODEARTS_CLI_SK=local-test-sk",
        ]

    def test_template_ignore_rules_and_public_parameter_boundary(self) -> None:
        self.assertEqual(
            ENV_EXAMPLE.read_text(encoding="utf-8").splitlines(),
            [
                "CODEARTS_CLI_PATH=",
                "CODEARTS_CLI_AK=",
                "CODEARTS_CLI_SK=",
            ],
        )
        ignore_lines = GITIGNORE.read_text(encoding="utf-8").splitlines()
        self.assertIn(".hvigor/", ignore_lines)
        self.assertIn(".env", ignore_lines)
        self.assertIn(".local/secrets/codearts.env", ignore_lines)
        self.assertIn("!.env.example", ignore_lines)

        text = LAUNCHER.read_text(encoding="utf-8")
        parameter_block = text[text.index("param(") : text.index(")\n\n$ErrorActionPreference")]
        self.assertIn("$Execute", parameter_block)
        self.assertIn("$ValidateOnly", parameter_block)
        self.assertIn("$InitializeSecretFileFromProcess", parameter_block)
        self.assertNotIn("$AccessKey", parameter_block)
        self.assertNotIn("$SecretKey", parameter_block)
        self.assertLess(text.index("strict_doctor_started"), text.index("runner_started"))
        self.assertNotIn("SYNTHETIC_READINESS", text.upper())

    def test_doctor_and_runner_receive_only_an_explicit_allowlist(self) -> None:
        text = LAUNCHER.read_text(encoding="utf-8")
        allowlist_start = text.index("$allowedInheritedEnvironmentNames = @(")
        allowlist_end = text.index("\n)\n$proxyEnvironmentNames", allowlist_start)
        inherited_allowlist = text[allowlist_start:allowlist_end]

        self.assertIn("$psi.Environment.Clear()", text)
        self.assertEqual(text.count("Invoke-CodeArtsSanitizedProcess `"), 3)
        self.assertNotIn("Invoke-HarnessProcess `", text)
        self.assertIn("parent_environment_inherited = $false", text)
        self.assertIn("values_recorded = $false", text)
        self.assertIn("Get-Date -Format 'yyyyMMdd-HHmmss'", text)
        self.assertIn(".Substring(0, 12)", text)
        self.assertNotIn("UNRELATED_SECRET_SENTINEL", inherited_allowlist)
        for forbidden_name_fragment in (
            "HUAWEICLOUD",
            "IAM_",
            "IOTDA",
            "WIFI",
            "MQTT",
            "DEEPSEEK",
            "MAAS",
            "PASSWORD",
            "TOKEN",
            "COOKIE",
        ):
            self.assertNotIn(forbidden_name_fragment, inherited_allowlist.upper())

    def test_unrelated_secret_sentinels_do_not_reach_a_sanitized_child(self) -> None:
        probe_script = self.test_root / "environment-policy-probe.ps1"
        quote = lambda value: "'" + str(value).replace("'", "''") + "'"
        probe_script.write_text(
            "\n".join(
                [
                    "$ErrorActionPreference = 'Stop'",
                    "try {",
                    "    . "
                    + quote(LAUNCHER)
                    + " -ValidateOnly -RepositoryRoot "
                    + quote(REPO_ROOT)
                    + " -SecretFile "
                    + quote(self.test_root / "missing.env"),
                    "} catch {",
                    "    # Loading the functions is sufficient for this local probe.",
                    "}",
                    "$env:UNRELATED_SECRET_SENTINEL = 'local-sentinel-value'",
                    "$env:HUAWEICLOUD_ACCESS_KEY = 'local-cloud-sentinel-value'",
                    "$env:HTTPS_PROXY = 'https://local-user:local-pass@proxy.invalid'",
                    "try {",
                    "    $policy = New-CodeArtsSanitizedChildEnvironment -Overrides @{}",
                    "    if ($policy.Values.ContainsKey('HTTPS_PROXY') -or 'HTTPS_PROXY' -notin $policy.RejectedProxyNames) {",
                    "        throw 'Credential-bearing proxy was not rejected.'",
                    "    }",
                    "    $childCommand = \"if (`$null -ne [Environment]::GetEnvironmentVariable('UNRELATED_SECRET_SENTINEL', 'Process') -or `$null -ne [Environment]::GetEnvironmentVariable('HUAWEICLOUD_ACCESS_KEY', 'Process')) { 'PRESENT' } else { 'ABSENT' }\"",
                    "    $result = Invoke-CodeArtsSanitizedProcess `",
                    "        -FilePath (Get-Process -Id $PID).Path `",
                    "        -ArgumentList @('-NoLogo', '-NoProfile', '-NonInteractive', '-Command', $childCommand) `",
                    "        -WorkingDirectory " + quote(REPO_ROOT) + " `",
                    "        -Environment $policy.Values",
                    "    if ($result.ExitCode -ne 0 -or $result.Stdout.Trim() -ne 'ABSENT') {",
                    "        throw 'Sanitized child inherited an unrelated secret sentinel.'",
                    "    }",
                    "    Write-Output 'SANITIZED_CHILD_ENVIRONMENT_PASS'",
                    "} finally {",
                    "    Remove-Item Env:UNRELATED_SECRET_SENTINEL -ErrorAction SilentlyContinue",
                    "    Remove-Item Env:HUAWEICLOUD_ACCESS_KEY -ErrorAction SilentlyContinue",
                    "    Remove-Item Env:HTTPS_PROXY -ErrorAction SilentlyContinue",
                    "}",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        completed = subprocess.run(
            [
                str(PWSH),
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-File",
                str(probe_script),
            ],
            cwd=REPO_ROOT,
            env=self.base_environment,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
            check=False,
        )
        combined = completed.stdout + completed.stderr
        self.assertEqual(completed.returncode, 0, combined)
        self.assertIn("SANITIZED_CHILD_ENVIRONMENT_PASS", completed.stdout)
        self.assertNotIn("local-sentinel-value", combined)
        self.assertNotIn("local-cloud-sentinel-value", combined)

    def test_initialize_validate_acl_and_refuse_overwrite_without_executing_cli(self) -> None:
        initialized = self.initialize_fixture()
        self.assertEqual(initialized.returncode, 0, initialized.stdout + initialized.stderr)
        self.assertIn("CODEARTS_SECRET_FILE_INITIALIZED", initialized.stdout)
        self.assertTrue(self.secret_file.is_file())

        # Elevated sessions may default new file owners to Administrators.
        # Initialization must create with the actual user's owner and DACL,
        # while retaining the production rejection of foreign-owned files.
        acl_probe = subprocess.run(
            [str(PWSH), "-NoProfile", "-NonInteractive", "-Command",
             "$f=Get-Item -LiteralPath $env:ACL_FIXTURE_PATH; "
             "$a=[IO.FileSystemAclExtensions]::GetAccessControl($f); "
             "$s=[Security.Principal.WindowsIdentity]::GetCurrent().User; "
             "if($a.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $s.Value) {exit 1}; "
             "if(-not $a.AreAccessRulesProtected) {exit 2}; "
             "$r=@($a.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])); "
             "if($r.Count -ne 1 -or $r[0].IdentityReference.Value -ne $s.Value) {exit 3}"],
            env={**self.base_environment, "ACL_FIXTURE_PATH": str(self.secret_file)},
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        self.assertEqual(acl_probe.returncode, 0, acl_probe.stdout + acl_probe.stderr)

        validated = self.run_launcher("-ValidateOnly")
        self.assertEqual(validated.returncode, 0, validated.stdout + validated.stderr)
        self.assertIn("CODEARTS_ENV_VALIDATION_OK", validated.stdout)

        original = self.secret_file.read_bytes()
        duplicate_initialize = self.initialize_fixture()
        self.assertNotEqual(duplicate_initialize.returncode, 0)
        self.assertIn("refusing to overwrite", duplicate_initialize.stdout + duplicate_initialize.stderr)
        self.assertEqual(self.secret_file.read_bytes(), original)

    def test_requires_exactly_one_action(self) -> None:
        no_action = self.run_launcher()
        self.assertNotEqual(no_action.returncode, 0)
        self.assertIn("Choose exactly one action", no_action.stdout + no_action.stderr)

        two_actions = self.run_launcher("-ValidateOnly", "-Execute")
        self.assertNotEqual(two_actions.returncode, 0)
        self.assertIn("Choose exactly one action", two_actions.stdout + two_actions.stderr)

    def test_validation_rejects_a_tracked_secret_path(self) -> None:
        completed = self.run_launcher(
            "-ValidateOnly",
            secret_file=REPO_ROOT / "README.md",
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("tracked by Git", completed.stdout + completed.stderr)

    def test_parser_rejects_unknown_duplicate_missing_empty_quotes_and_whitespace(self) -> None:
        initialized = self.initialize_fixture()
        self.assertEqual(initialized.returncode, 0, initialized.stdout + initialized.stderr)

        valid = self.valid_records()
        cases = {
            "unknown": valid + ["UNKNOWN=value"],
            "duplicate": valid + ["CODEARTS_CLI_AK=second-value"],
            "missing": valid[:-1],
            "empty": [valid[0], valid[1], "CODEARTS_CLI_SK="],
            "double_quote": [valid[0], 'CODEARTS_CLI_AK="local-test-ak"', valid[2]],
            "single_quote": [valid[0], "CODEARTS_CLI_AK='local-test-ak'", valid[2]],
            "leading_space": [valid[0], "CODEARTS_CLI_AK= local-test-ak", valid[2]],
            "trailing_space": [valid[0], "CODEARTS_CLI_AK=local-test-ak ", valid[2]],
            "blank_record": [valid[0], "", valid[1], valid[2]],
        }
        for label, records in cases.items():
            with self.subTest(label=label):
                self.write_secret_records(records)
                completed = self.run_launcher("-ValidateOnly")
                combined = completed.stdout + completed.stderr
                self.assertNotEqual(completed.returncode, 0, combined)
                self.assertNotIn("CODEARTS_ENV_VALIDATION_OK", combined)
                self.assertNotIn("local-test-sk", combined)

    def test_validation_rejects_acl_with_another_reader(self) -> None:
        initialized = self.initialize_fixture()
        self.assertEqual(initialized.returncode, 0, initialized.stdout + initialized.stderr)
        acl_change = subprocess.run(
            ["icacls", str(self.secret_file), "/grant", "*S-1-5-32-545:(R)"],
            cwd=REPO_ROOT,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
            check=False,
        )
        self.assertEqual(acl_change.returncode, 0, acl_change.stdout + acl_change.stderr)

        completed = self.run_launcher("-ValidateOnly")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn(
            "ACL must contain exactly one access rule",
            completed.stdout + completed.stderr,
        )

    def test_execute_stops_before_doctor_when_secret_is_invalid_and_writes_receipt(self) -> None:
        evidence_root = self.test_root / "evidence"
        run_directory = evidence_root / "attempt"
        completed = self.run_launcher(
            "-Execute",
            "-EvidenceRoot",
            str(evidence_root),
            "-RunDirectory",
            str(run_directory),
        )
        self.assertNotEqual(completed.returncode, 0)
        self.assertTrue((run_directory / "launcher.stdout.log").is_file())
        self.assertTrue((run_directory / "launcher.stderr.log").is_file())
        self.assertTrue((run_directory / "launcher-receipt.json").is_file())
        self.assertFalse((run_directory / "doctor.stdout.log").exists())
        self.assertFalse((run_directory / "runner.stdout.log").exists())
        receipt = json.loads((run_directory / "launcher-receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["status"], "FAIL")
        self.assertTrue(receipt["credentials_cleared"])


if __name__ == "__main__":
    unittest.main()
