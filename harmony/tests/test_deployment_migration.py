"""Offline deployment/build configuration checks; no SDK, credentials or devices used."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
HARMONY = ROOT / "harmony"
HELPER = HARMONY / "internal" / "Prepare-HarmonyBuild.ps1"
PWSH = shutil.which("pwsh") or shutil.which("powershell")


class DeploymentSourceTests(unittest.TestCase):
    def test_no_hidden_client_or_ability_deployment_defaults(self) -> None:
        ability = (HARMONY / "entry/src/main/ets/entryability/EntryAbility.ets").read_text(encoding="utf-8")
        page = (HARMONY / "entry/src/main/ets/pages/index.ets").read_text(encoding="utf-8")
        deployment = page[page.index("class AgentDeployment {"):page.index("interface DemoStoredRequest")]
        required = deployment[deployment.index("  private static required("):deployment.index("  private static optional(")]
        self.assertIn("throw new Error(", required)
        self.assertNotIn("return 'http", required)
        self.assertNotIn("DEFAULT_CONFIG", ability)
        self.assertNotIn("dataPreferences", ability)
        self.assertNotIn("getPreferencesSync", ability)
        self.assertNotRegex(ability + required, r"(?:https?|wss?)://[^'\s]+")
        self.assertNotIn("finals-agent-", ability + page)
        self.assertNotIn("finals-relay-", ability + page)
        self.assertIn("onNewWant(want: Want", ability)
        self.assertIn("'jbg.productAgent.serviceToken'", ability)
        # Both cold and warm launch use the same replace-all writer. The optional
        # service token is cleared as well when missing/wrongly typed/blank.
        for lifecycle in ("onCreate(want: Want", "onNewWant(want: Want"):
            start = ability.index(lifecycle)
            end = ability.index("\n  }", start)
            self.assertIn("this.syncDeployment(want)", ability[start:end])
        writer = ability[ability.index("  private syncDeployment(want: Want)"):]
        self.assertIn("for (const key of MANAGED_KEYS)", writer)
        self.assertIn("typeof raw === 'string'", writer)
        self.assertIn("let value: string = ''", writer)
        self.assertIn("AppStorage.setOrCreate<string>(key, value)", writer)
        self.assertIn("AppStorage.setOrCreate<string>(key, value)", ability)
        self.assertIn("let value: string = ''", ability)
        self.assertEqual(page.count("if (!AgentClient.deploymentIsCurrent())"), 2)
        self.assertIn("current.apiToken === AgentClient.apiToken", page)
        for key in ("PRINCIPAL_KEY", "LIGHTING_DEVICE_KEY", "ENVIRONMENT_DEVICE_KEY"):
            self.assertIn("AgentDeployment.required(AgentDeployment." + key, deployment)

    def test_deployment_and_signing_templates_are_empty(self) -> None:
        deployment = json.loads((HARMONY / "deployment.example.json").read_text(encoding="utf-8"))
        for key in ("jbg.productAgent.baseUrl", "jbg.productAgent.apiToken", "jbg.productAgent.serviceToken", "jbg.productAgent.principal",
                    "jbg.productAgent.lightingDeviceId", "jbg.productAgent.environmentDeviceId",
                    "jbg.voice.relayUrl", "jbg.voice.relayToken"):
            self.assertEqual(deployment[key], "")
        signing = json.loads((HARMONY / "signing-config.example.json").read_text(encoding="utf-8"))
        self.assertTrue(all(value == "" for key, value in signing.items() if key != "signAlg"))
        profile = json.loads((HARMONY / "build-profile.json5").read_text(encoding="utf-8"))
        self.assertEqual(profile["app"]["signingConfigs"], [])
        self.assertTrue(all("signingConfig" not in product for product in profile["app"]["products"]))


@unittest.skipUnless(PWSH, "PowerShell is required for executable staging checks")
class BuildPreparationTests(unittest.TestCase):
    def setUp(self) -> None:
        local = ROOT / ".local"
        local.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="harmony-test-", dir=local)
        self.fixture = Path(self.temporary.name)
        self.assertTrue(self.fixture.resolve().is_relative_to(local.resolve()))
        self.repo = self.fixture / "repo"
        self.source = self.repo / "harmony"
        self.source.mkdir(parents=True)
        self.profile = {"app": {"signingConfigs": [], "products": [{"name": "default"}]}, "modules": []}
        (self.source / "build-profile.json5").write_text(json.dumps(self.profile), encoding="utf-8")
        (self.source / "source.ets").write_text("fixture source", encoding="utf-8")
        self.stage = self.fixture / "stage"
        self.config = self.repo / ".local" / "signing.json"
        self.config.parent.mkdir()
        self.material = {
            "certpath": "certificate.cer", "keyAlias": "test-only-alias",
            "keyPassword": "test-only-password", "profile": "profile.p7b",
            "signAlg": "SHA256withECDSA", "storeFile": "identity.p12",
            "storePassword": "test-only-password",
        }
        for field in ("certpath", "profile", "storeFile"):
            (self.config.parent / self.material[field]).write_text("inert test fixture", encoding="utf-8")
        self.write_material()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def write_material(self) -> None:
        self.config.write_text(json.dumps(self.material), encoding="utf-8")

    def invoke(self, body: str, **extra: str) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env.update({"HARMONY_TEST_HELPER": str(HELPER), "HARMONY_TEST_REPO": str(self.repo),
                    "HARMONY_TEST_SOURCE": str(self.source), "HARMONY_TEST_STAGE": str(self.stage),
                    "HARMONY_TEST_CONFIG": str(self.config)})
        env.update(extra)
        return subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command",
                               "$ErrorActionPreference='Stop'; . $env:HARMONY_TEST_HELPER; " + body],
                              env=env, capture_output=True, text=True, encoding="utf-8", timeout=30)

    def load_material(self) -> str:
        return "$material = Get-HarmonySigningMaterial -ConfigPath $env:HARMONY_TEST_CONFIG -RepositoryRoot $env:HARMONY_TEST_REPO; "

    def test_unsigned_stage_excludes_old_outputs_and_does_not_touch_source(self) -> None:
        for name in ("entry/build/old.hap", "oh_modules/cached.txt", ".hvigor/cache.txt", "local.properties"):
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("old machine fixture", encoding="utf-8")
        original = (self.source / "build-profile.json5").read_bytes()
        result = self.invoke("New-HarmonyBuildStage -SourceRoot $env:HARMONY_TEST_SOURCE -StageRoot $env:HARMONY_TEST_STAGE | Out-Null")
        self.assertEqual(result.returncode, 0, result.stderr)
        profile = json.loads((self.stage / "build-profile.json5").read_text(encoding="utf-8-sig"))
        self.assertEqual(profile["app"]["signingConfigs"], [])
        self.assertEqual((self.source / "build-profile.json5").read_bytes(), original)
        self.assertTrue((self.stage / "source.ets").is_file())
        for name in ("entry/build/old.hap", "oh_modules/cached.txt", ".hvigor/cache.txt", "local.properties"):
            self.assertFalse((self.stage / name).exists())

    def test_signing_overlay_only_changes_ignored_stage(self) -> None:
        original = (self.source / "build-profile.json5").read_bytes()
        result = self.invoke(self.load_material() + "New-HarmonyBuildStage -SourceRoot $env:HARMONY_TEST_SOURCE -StageRoot $env:HARMONY_TEST_STAGE -SigningMaterial $material | Out-Null")
        self.assertEqual(result.returncode, 0, result.stderr)
        profile = json.loads((self.stage / "build-profile.json5").read_text(encoding="utf-8-sig"))
        self.assertEqual(profile["app"]["products"][0]["signingConfig"], "local")
        material = profile["app"]["signingConfigs"][0]["material"]
        self.assertEqual(Path(material["storeFile"]), self.config.parent / "identity.p12")
        self.assertEqual((self.source / "build-profile.json5").read_bytes(), original)
        self.assertNotIn("test-only-password", result.stdout + result.stderr)

    def test_outside_local_config_is_rejected(self) -> None:
        outside = self.repo / "signing.json"
        outside.write_text(self.config.read_text(encoding="utf-8"), encoding="utf-8")
        result = self.invoke(self.load_material(), HARMONY_TEST_CONFIG=str(outside))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("under ignored repository .local", result.stderr)

    def test_missing_field_wrong_type_and_missing_file_are_rejected(self) -> None:
        original = self.material.copy()
        for change in ({"keyPassword": None}, {"certpath": "missing.cer"}, {"keyAlias": "line\nbreak"}):
            with self.subTest(change=next(iter(change))):
                self.material = original | change
                self.write_material()
                result = self.invoke(self.load_material())
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("test-only-password", result.stdout + result.stderr)
        self.material = original
        del self.material["keyAlias"]
        self.write_material()
        self.assertNotEqual(self.invoke(self.load_material()).returncode, 0)

    def test_identity_in_source_tree_is_rejected(self) -> None:
        identity = self.source / "not-a-real-identity.p12"
        identity.write_text("fixture", encoding="utf-8")
        self.material["storeFile"] = str(identity)
        self.write_material()
        result = self.invoke(self.load_material())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must stay in .local", result.stderr)

    def test_existing_stage_is_not_overwritten(self) -> None:
        self.stage.mkdir()
        (self.stage / "sentinel").write_text("keep", encoding="utf-8")
        result = self.invoke("New-HarmonyBuildStage -SourceRoot $env:HARMONY_TEST_SOURCE -StageRoot $env:HARMONY_TEST_STAGE | Out-Null")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.stage / "sentinel").read_text(encoding="utf-8"), "keep")

    def test_explicit_missing_deveco_does_not_fallback_or_stage(self) -> None:
        result = self.invoke("& $env:HARMONY_TEST_BUILD", HARMONY_TEST_BUILD=str(HARMONY / "build.ps1"),
                             DEVECO_STUDIO_HOME=str(self.fixture / "missing-studio"),
                             XINGSPACE_HARMONY_BUILD_ROOT=str(self.stage))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("automatic fallback is disabled", result.stderr)
        self.assertFalse(self.stage.exists())

    def test_failed_dependency_install_restores_environment_and_location(self) -> None:
        # Deliberately failing local commands test cleanup, not a real SDK build.
        studio = self.fixture / "fake-studio"
        for name, content in {
            "tools/hvigor/bin/hvigorw.bat": "@exit /b 99\n",
            "tools/ohpm/bin/ohpm.bat": "@exit /b 17\n",
            "tools/node/node.exe": "inert fixture",
            "jbr/bin/java.exe": "inert fixture",
        }.items():
            path = studio / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="ascii")
        (studio / "sdk").mkdir()
        shutil.copyfile(HARMONY / "build.ps1", self.source / "build.ps1")
        helper = self.source / "internal" / HELPER.name
        helper.parent.mkdir()
        shutil.copyfile(HELPER, helper)
        har = self.repo / ".local/tmp/sherpa_onnx.har"
        har.parent.mkdir()
        har.write_text("inert fixture", encoding="ascii")
        models = self.repo / ".local/models/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"
        models.mkdir(parents=True)
        for name in ("encoder-epoch-13-avg-2-chunk-8-left-64.int8.onnx",
                     "decoder-epoch-13-avg-2-chunk-8-left-64.onnx",
                     "joiner-epoch-13-avg-2-chunk-8-left-64.int8.onnx", "tokens.txt"):
            (models / name).write_text("inert fixture", encoding="ascii")
        body = """
        $names = @('PATH','JAVA_HOME','NODE_HOME','DEVECO_SDK_HOME','OHOS_BASE_SDK_HOME');
        $before = @{}; foreach($name in $names) { $before[$name] = [Environment]::GetEnvironmentVariable($name) };
        $locationBefore = (Get-Location).Path;
        $expectedFailure = $false;
        try { & $env:HARMONY_TEST_BUILD } catch {
            if ($_.Exception.Message -notmatch 'dependency install failed with exit code 17') { throw };
            $expectedFailure = $true
        };
        if (-not $expectedFailure) { throw 'Expected deliberate dependency failure' };
        foreach($name in $names) {
            if ([Environment]::GetEnvironmentVariable($name) -cne $before[$name]) { throw ('Environment was not restored: ' + $name) }
        };
        if ((Get-Location).Path -ne $locationBefore) { throw 'Location was not restored' };
        Write-Output 'BUILD_FAILURE_CLEANUP_PASS'
        """
        result = self.invoke(body, HARMONY_TEST_BUILD=str(self.source / "build.ps1"),
                             DEVECO_STUDIO_HOME=str(studio), OHOS_BASE_SDK_HOME=str(studio / "sdk"),
                             DEVECO_SDK_HOME="caller-sdk-marker", JAVA_HOME="caller-java-marker",
                             NODE_HOME="caller-node-marker", XINGSPACE_HARMONY_BUILD_ROOT=str(self.stage))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BUILD_FAILURE_CLEANUP_PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
