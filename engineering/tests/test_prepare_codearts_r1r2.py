from __future__ import annotations

import tempfile
import unittest
import subprocess
from unittest import mock
from pathlib import Path

import engineering.scripts.prepare_codearts_r1r2 as prepare
from engineering.scripts.prepare_codearts_r1r2 import (
    REPO_ROOT,
    _split_repeated_csv,
    _write_commands,
    _write_prompt,
)


class CodeArtsR1R2PrepareTests(unittest.TestCase):
    def test_array_arguments_accept_repeated_or_comma_separated_values(self) -> None:
        self.assertEqual(
            _split_repeated_csv(
                [
                    "cloud.iotda.device.registration,gateway.device.routing",
                    " gateway.command.readback ",
                ]
            ),
            [
                "cloud.iotda.device.registration",
                "gateway.device.routing",
                "gateway.command.readback",
            ],
        )

    def test_r1r2_launcher_script_parses_in_windows_powershell(self) -> None:
        launcher = REPO_ROOT / "engineering" / "tools" / "codearts-r1r2-launcher.ps1"

        parsed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"[scriptblock]::Create((Get-Content -Raw '{launcher}')) | Out-Null",
            ],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )

        self.assertEqual(parsed.returncode, 0, parsed.stdout)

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
            self.assertIn("function Invoke-CodeArtsRun", text)
            self.assertIn("$script:CodeArtsChildExit = 1", text)
            self.assertIn("$CodeArtsExit = $script:CodeArtsChildExit", text)
            self.assertIn("$ModelsExit = $script:CodeArtsChildExit", text)
            self.assertIn("Invoke-CodeArtsRun -Model $FallbackModel", text)
            self.assertIn("CODEARTS_GUARD_FAIL", text)
            self.assertIn("FORBIDDEN_TRUNCATED_VERIFICATION_COMMAND", text)
            self.assertIn("FORBIDDEN_REPO_ROOT_GATEWAY_TEST_PYTHONPATH_DOT", text)
            self.assertIn("FORBIDDEN_CODEARTS_CREDENTIAL_WRAPPER_CALL", text)
            self.assertIn("FORBIDDEN_DIRECT_CREDENTIAL_READ", text)
            self.assertIn("FORBIDDEN_ENV_VALUE_DUMP", text)
            self.assertIn("FORBIDDEN_LOCAL_EVIDENCE_READ", text)
            self.assertIn("$EngineeringValidationLastStatus", text)
            self.assertIn('$EngineeringValidationLastStatus = "OK"', text)
            self.assertIn('$EngineeringValidationLastStatus = "FAILED"', text)
            self.assertIn('$EngineeringValidationLastStatus -eq "FAILED"', text)
            self.assertIn("VERIFICATION_STDOUT_FAILURE", text)
            self.assertIn("WS63_BUILD_NOT_PROVEN", text)
            self.assertIn("DUMMY_ENVIRONMENT_USED_AS_BUILD_PROOF", text)
            self.assertIn("TASK_COMPLETED_WITH_FAILED_BUILD", text)
            self.assertIn("ENVIRONMENT_INVALID", text)
            self.assertIn("InferHub.ModelArts.81112.403", text)
            self.assertIn("CODEARTS_MODEL_FALLBACK", text)
            self.assertIn("huaweicloud-maas/openpangu-2.0-pro", text)
            self.assertIn("HUAWEI_CREDENTIAL_DIR", text)
            self.assertIn("./tools/run_with_huawei_env.py", text)
            self.assertIn("& $CodeArtsExecutable @ChildArgs", text)
            self.assertNotIn("$CodeArtsExit = Invoke-CodeArtsRun", text)
            self.assertNotIn("$ModelsExit = Invoke-CodeArtsChild", text)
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

    def test_r1r2_launcher_defaults_bound_tasks_to_replace_examples(self) -> None:
        launcher = REPO_ROOT / "engineering" / "tools" / "codearts-r1r2-launcher.ps1"
        text = launcher.read_text(encoding="utf-8")

        self.assertIn("[switch]$KeepExamples", text)
        self.assertIn(
            "$autoReplaceExamples = $BindActiveTask -and -not $KeepExamples",
            text,
        )
        self.assertIn("if ($ReplaceExamples -or $autoReplaceExamples)", text)
        self.assertNotIn("Select-Object -First 1", text)

    def test_cloud_gateway_prompt_contains_bounded_phase_guardrails(self) -> None:
        local_root = REPO_ROOT / ".local"
        local_root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="prepare-codearts-", dir=local_root) as directory:
            prompt_path = Path(directory) / "codearts_prompt.md"

            _write_prompt(
                prompt_path,
                "register Huawei cloud device and finalize gateway",
                "room_node_01",
                {"task_id": "task", "task_path": "engineering/examples/task.task.yaml"},
                list(prepare.DEFAULT_FORBIDDEN_SOURCES),
                "cloud-gateway",
                True,
            )

            text = prompt_path.read_text(encoding="utf-8")
            self.assertIn("bounded Huawei Cloud / IoTDA", text)
            self.assertIn("tools/write_gateway_config_from_env.py", text)
            self.assertIn("inspect-aiot-project", text)
            self.assertIn("propagate-interface-change", text)
            self.assertIn("record-engineering-memory", text)
            self.assertIn("PHASE_DONE <phase> <evidence>", text)
            self.assertIn("RESTART_RECOMMENDED <reason>", text)
            self.assertIn("不要整文件读入上下文", text)
            self.assertIn("ACTIVE Engineering Memory 只可用于失败模式、守卫和流程约束", text)
            self.assertIn("不得把 Memory 中关于上一轮温湿度任务的任何硬件事实", text)
            self.assertIn("Select-String -SimpleMatch", text)
            self.assertIn("不需要仓库改动", text)
            self.assertIn("幂等依据", text)
            self.assertIn("`product_ref`、`disposition`、`logical_devices`", text)
            self.assertIn("不得写成 `product_id` 或 `manifest_path`", text)
            self.assertIn("不得把 Capability Registry 的 `source_manifest`、`kind`、`preconditions`", text)
            self.assertIn("不得引用 `.local/` 日志路径", text)
            self.assertIn("只提取最小事实和接口签名", text)
            self.assertIn("不得用 `echo $env:...`", text)
            self.assertIn("fresh clone probe directories", text)
            self.assertIn("本轮任何命令都不要使用 `Select-Object -First`", text)
            self.assertIn("这包括搜索摘要、Memory 摘要、测试摘要", text)
            self.assertIn("raw log 中出现这些命令会使本轮直接无效", text)
            self.assertIn("`Select-Object -Last`", text)
            self.assertIn("工具 metadata 中的 exit/status 不能覆盖 stdout/stderr", text)
            self.assertIn("不得修改测试期望来迎合当前错误输出", text)
            self.assertIn("检查原始命令退出码", text)
            self.assertIn("不要给 validator/tests/doctor/sync-cloud 追加任何管道", text)
            self.assertIn("active EngineeringTask acceptance matrix", text)
            self.assertIn("book/project.json.next_engineering_gate", text)
            self.assertIn("`repository_baseline` 和 `capabilities_before`", text)
            self.assertIn("不要把它们改写成事后 VERIFIED", text)
            self.assertIn("cloud-gateway R2/R3 标准命令", text)
            self.assertIn("python ./tools/run_gateway_cloud_checks.py --target-device room_node_01", text)
            self.assertIn("该标准命令成功后，不要再手工运行带管道或截断的 validator/tests/doctor/sync-cloud 复核", text)
            self.assertIn("python ./tools/write_gateway_config_from_env.py --target-device room_node_01", text)
            self.assertIn("$env:PYTHONPATH = \"gateway\"", text)
            self.assertIn("python -m unittest discover -s gateway/tests -v", text)
            self.assertIn("python -m compileall -q gateway/iot_gateway", text)
            self.assertIn("python -m iot_gateway.cli doctor", text)
            self.assertIn("python -m iot_gateway.cli sync-cloud", text)
            self.assertIn("device-r1r2 / WS63 R2 标准命令", text)
            self.assertIn("python -m unittest hardware.ws63.tests.test_env_node_logic -v", text)
            self.assertIn("pwsh -NoProfile -File .\\hardware\\ws63\\workflow.ps1 -Action Build -Profile ENV_NODE", text)
            self.assertIn("不得用软件单测冒充固件构建通过", text)
            self.assertIn("最终成功必须包含 `workflow.ps1 -Action Build -Profile ENV_NODE`", text)
            self.assertIn("不得创建或修改 `.local/ws63/environment.json`", text)
            self.assertIn("不得声明 CRC", text)
            self.assertIn("文档、Manifest 和 Registry 的声明必须落后或等于代码证据", text)
            self.assertNotIn("python ./tools/run_with_huawei_env.py --cred-dir $env:HUAWEI_CREDENTIAL_DIR", text)
            self.assertIn("从仓库根运行 Gateway 测试时，`PYTHONPATH` 必须是 `gateway`，不是 `.`", text)
            self.assertIn("最终 Git diff 摘要不得把 `.local` 文件列为仓库修改", text)
            self.assertIn("active task、book gate、Registry 三者是否已一致收口", text)
            self.assertIn("启动 helper 已通过仓库 wrapper 注入", text)
            self.assertIn("CodeArts 内部不要再调用 `tools/run_with_huawei_env.py`", text)
            self.assertIn("静默生成 `.local/gateway/config.json`", text)
            self.assertIn("`HUAWEI_CREDENTIAL_DIR` 不会暴露给 CodeArts 子进程", text)
            self.assertIn("不得尝试查找、枚举", text)
            self.assertIn("`Get-ChildItem Env:*`", text)
            self.assertIn("`.local/codearts_r1r2_runs`", text)
            self.assertIn("`Get-Content`", text)
            self.assertIn("`Select-String`", text)
            self.assertIn("`HTTP连接信息.txt`", text)
            self.assertIn("`MQTT连接信息.txt`", text)
            self.assertIn("`项目ID.txt`", text)
            self.assertIn("`用户key.csv`", text)
            self.assertIn("`MaasKey.txt`", text)
            self.assertIn("`wifi密码.txt`", text)
            self.assertIn("即使 wrapper 会脱敏", text)

    def test_cloud_gateway_bound_task_uses_valid_cloud_product_shape(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepare-codearts-cloud-shape-") as directory:
            root = Path(directory)
            examples = root / "engineering" / "examples"
            devices = root / "engineering" / "registry" / "devices"
            (root / "book").mkdir(parents=True)
            examples.mkdir(parents=True)
            devices.mkdir(parents=True)
            (root / "book" / "project.json").write_text("{}\n", encoding="utf-8")
            (devices / "room_node_01.yaml").write_text("identity: {}\n", encoding="utf-8")
            (registry := root / "engineering" / "registry").mkdir(parents=True, exist_ok=True)
            (registry / "capabilities.yaml").write_text(
                "schema_version: '1.1'\n"
                "capabilities:\n"
                "  - capability_id: cloud.iotda.device.registration\n"
                "    provider: gateway\n"
                "    lifecycle: CURRENT\n"
                "    inputs: {cloud_device_id: string}\n"
                "    outputs: {status: OK|ERROR}\n"
                "    contract_path: null\n"
                "    related_command: null\n"
                "    related_tool: null\n"
                "    note: registered capability\n"
                "    verification:\n"
                "      claim: PRESENCE\n"
                "      status: VERIFIED\n"
                "      scope: SOFTWARE\n"
                "      evidence_level: E1\n"
                "      sources: [gateway/iot_gateway/cloud.py]\n",
                encoding="utf-8",
            )

            with mock.patch.object(prepare, "REPO_ROOT", root), mock.patch.object(
                prepare, "EXAMPLES_ROOT", examples
            ):
                result = prepare._bind_active_task(
                    goal="gateway",
                    task_id="gateway-task",
                    target_device="room_node_01",
                    requested_capabilities=["cloud.iotda.device.registration"],
                    replace_examples=False,
                    profile="cloud-gateway",
                    allow_r3_cloud=True,
                )

            task_text = (root / result["task_path"]).read_text(encoding="utf-8")
            self.assertIn("product_ref: UNKNOWN", task_text)
            self.assertIn("disposition: UNKNOWN", task_text)
            self.assertIn("logical_devices:", task_text)
            self.assertIn("exact_model_manifest: null", task_text)
            self.assertIn("capability_id: cloud.iotda.device.registration", task_text)
            self.assertIn("lifecycle: CURRENT", task_text)
            self.assertIn("provider: gateway", task_text)
            self.assertIn("scope: CLOUD", task_text)
            self.assertIn("evidence_level: E0", task_text)
            self.assertIn("Target for this run: refresh this already-registered capability", task_text)
            self.assertIn("registered capability", task_text)
            self.assertNotIn("source_manifest:", task_text)
            self.assertNotIn("product_id:", task_text)
            self.assertNotIn("manifest_path: gateway", task_text)

    def test_replace_examples_preserves_registry_examples_and_replaces_old_active_task(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepare-codearts-replace-") as directory:
            root = Path(directory)
            examples = root / "engineering" / "examples"
            registry = root / "engineering" / "registry"
            (root / "book").mkdir(parents=True)
            examples.mkdir(parents=True)
            registry.mkdir(parents=True)
            (root / "book" / "project.json").write_text(
                '{"active_task":{"task_id":"old","task_path":"engineering/examples/active.task.yaml"}}\n',
                encoding="utf-8",
            )
            (registry / "capabilities.yaml").write_text(
                "capabilities:\n"
                "  - capability_id: bridge.sle_uplink\n"
                "    source_manifest: engineering/examples/keep.manifest.yaml\n",
                encoding="utf-8",
            )
            keep = examples / "keep.manifest.yaml"
            draft = examples / "draft.manifest.yaml"
            active = examples / "active.task.yaml"
            stale = examples / "stale.task.yaml"
            stale_json = examples / "stale.json"
            for path in (keep, draft, active, stale, stale_json):
                path.write_text("x: y\n", encoding="utf-8")

            with mock.patch.object(prepare, "REPO_ROOT", root), mock.patch.object(
                prepare, "EXAMPLES_ROOT", examples
            ):
                prepare._bind_active_task(
                    goal="new task",
                    task_id="new-task",
                    target_device="env_node_01",
                    requested_capabilities=["sensor.temperature.read"],
                    replace_examples=True,
                    profile="device-r1r2",
                    allow_r3_cloud=False,
                )

            self.assertTrue(keep.exists())
            self.assertTrue(draft.exists())
            self.assertFalse(active.exists())
            self.assertFalse(stale.exists())
            self.assertFalse(stale_json.exists())

    def test_env_node_create_task_binds_draft_manifest_and_sle_acceptance(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepare-codearts-env-node-") as directory:
            root = Path(directory)
            examples = root / "engineering" / "examples"
            devices = root / "engineering" / "registry" / "devices"
            (root / "book").mkdir(parents=True)
            examples.mkdir(parents=True)
            devices.mkdir(parents=True)
            (root / "book" / "project.json").write_text("{}\n", encoding="utf-8")
            (devices / "room_node_01.yaml").write_text("identity: {}\n", encoding="utf-8")
            (root / "engineering" / "registry").mkdir(parents=True, exist_ok=True)
            (root / "engineering" / "registry" / "capabilities.yaml").write_text(
                "schema_version: '1.1'\ncapabilities: []\n",
                encoding="utf-8",
            )
            (examples / "env_node_01.manifest.yaml").write_text(
                "schema_version: '1.1'\nkind: device_manifest\nidentity: {}\n",
                encoding="utf-8",
            )

            with mock.patch.object(prepare, "REPO_ROOT", root), mock.patch.object(
                prepare, "EXAMPLES_ROOT", examples
            ):
                result = prepare._bind_active_task(
                    goal="env sensing",
                    task_id="env-task",
                    target_device="env_node_01",
                    requested_capabilities=["sensor.temperature.read", "sensor.humidity.read"],
                    replace_examples=False,
                    profile="device-r1r2",
                    allow_r3_cloud=False,
                )

            task = (root / result["task_path"]).read_text(encoding="utf-8")
            self.assertIn("type: CREATE_DEVICE", task)
            self.assertIn("draft_manifest_path: engineering/examples/env_node_01.manifest.yaml", task)
            self.assertIn("selected: SLE_BRIDGE", task)
            self.assertIn("role: SLE_T_NODE", task)
            self.assertIn("role: SLE_G_BRIDGE", task)
            self.assertIn("transport: SLE", task)
            for dimension in (
                "STATE_ISOLATION",
                "FAILURE_ISOLATION",
                "EVENT_ISOLATION",
                "COMMAND_ISOLATION",
                "CLOUD_MAPPING_ISOLATION",
                "BRIDGE_ATTRIBUTION",
                "SLE_LINK_FAILURE_ISOLATION",
            ):
                self.assertIn(f"dimension: {dimension}", task)


if __name__ == "__main__":
    unittest.main()
