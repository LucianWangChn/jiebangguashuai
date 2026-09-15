from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "harmony" / "entry" / "src" / "main" / "ets" / "pages" / "index.ets"
README = ROOT / "harmony" / "README.md"
ENTRY_ABILITY = ROOT / "harmony" / "entry" / "src" / "main" / "ets" / "entryability" / "EntryAbility.ets"
MODULE_PROFILE = ROOT / "harmony" / "entry" / "src" / "main" / "module.json5"
BUILD_SCRIPT = ROOT / "harmony" / "build.ps1"
VOICE_CONTROLLER = ROOT / "harmony" / "entry" / "src" / "main" / "ets" / "voice" / "VoiceController.ets"


class ProductAgentBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = SOURCE.read_text(encoding="utf-8")
        cls.readme = README.read_text(encoding="utf-8")
        cls.entry_ability = ENTRY_ABILITY.read_text(encoding="utf-8")
        cls.module_profile = MODULE_PROFILE.read_text(encoding="utf-8")
        cls.voice_controller = VOICE_CONTROLLER.read_text(encoding="utf-8")

    def test_only_frozen_product_agent_routes_are_used(self) -> None:
        required = (
            "/api/v1/requests",
            "/api/v1/authorizations",
            "/api/v1/tasks?request_id=",
            "/api/v1/snapshot?device_id=",
        )
        for route in required:
            self.assertIn(route, self.source)

        forbidden = (
            "/api/v1/devices/",
            "/commands",
            "/autonomy/confirm",
            "/events",
            "@ohos.net.webSocket",
            "createWebSocket",
        )
        for value in forbidden:
            self.assertNotIn(value, self.source)

    def test_harmony_submits_natural_language_not_gateway_command_shape(self) -> None:
        match = re.search(
            r"const payload: AgentRequestPayload = \{(?P<body>.*?)\n    \}",
            self.source,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        assert match is not None
        fields = set(re.findall(r"^\s+(\w+):", match.group("body"), re.MULTILINE))
        self.assertEqual(fields, {"request_id", "device_id", "principal", "text"})
        for forbidden_field in ("schema_version:", "type:", "command:", "args:"):
            self.assertNotIn(forbidden_field, match.group("body"))

    def test_authorization_and_task_recovery_keep_the_same_request_id(self) -> None:
        self.assertIn("principal: AgentClient.principal", self.source)
        self.assertIn("recoverUncertainPost(requestId", self.source)
        self.assertIn("return AgentClient.getTaskValidated(requestId, expectedDeviceId)", self.source)
        self.assertIn("encodeURIComponent(requestId)", self.source)
        self.assertEqual(self.source.count("AgentClient.genRequestId()"), 1)
        self.assertIn("record.status === TASK_UNKNOWN", self.source)

    def test_only_explicit_4xx_skips_uncertain_post_recovery(self) -> None:
        self.assertIn(
            "error.statusCode >= 400 && error.statusCode < 500",
            self.source,
        )
        self.assertIn(
            "5xx、超时、网络错误和成功响应解析异常都不能证明 POST 未到达",
            self.source,
        )
        self.assertRegex(
            self.source,
            re.compile(
                r"httpPost\('/api/v1/requests'.*?parseTask\(txt, requestId, deviceId\).*?"
                r"recoverUncertainPost\(requestId, e, deviceId\)",
                re.DOTALL,
            ),
        )
        self.assertRegex(
            self.source,
            re.compile(
                r"httpPost\('/api/v1/authorizations'.*?parseTask\(txt, requestId, deviceId\).*?"
                r"recoverUncertainPost\(requestId, e, deviceId\)",
                re.DOTALL,
            ),
        )

    def test_task_records_fail_closed_on_identity_mismatch(self) -> None:
        self.assertIn("task.request_id !== expectedRequestId", self.source)
        self.assertIn("TaskRecord request_id mismatch", self.source)
        self.assertIn("expectedDeviceId !== null && task.device_id !== expectedDeviceId", self.source)
        self.assertIn("TaskRecord device_id mismatch", self.source)
        self.assertIn("parseTask(txt, requestId, deviceId)", self.source)
        self.assertIn("validateTask(task, requestId, expectedDeviceId)", self.source)
        self.assertNotIn("parseTask(txt, requestId, null)", self.source)
        self.assertNotIn("getTaskValidated(requestId, null)", self.source)

    def test_authorization_polling_and_resume_keep_device_binding(self) -> None:
        self.assertIn("jbg.productAgent.activeDeviceId", self.source)
        self.assertIn("beginRequest(requestId, deviceId)", self.source)
        self.assertIn("bindingMatches(requestId, deviceId)", self.source)
        self.assertIn("authorize(requestId: string, deviceId: string, approved: boolean)", self.source)
        self.assertIn("AgentClient.authorize(rid, deviceId, approved)", self.source)
        self.assertIn("AgentClient.authorize(rid, deviceId, false)", self.source)
        self.assertIn("AgentClient.getTask(requestId, deviceId)", self.source)
        self.assertIn("AgentClient.getTask(record.request_id, record.device_id)", self.source)
        self.assertIn("task.device_id !== this.pendingDeviceId", self.source)
        self.assertIn("本地任务缺少 request_id/device_id 身份绑定", self.source)
        self.assertIn("AppStorage.setOrCreate<string>(AgentDeployment.ACTIVE_DEVICE_KEY, '')", self.source)

    def test_pending_authorization_reopens_for_same_decision_retry(self) -> None:
        self.assertIn("task.request_id !== this.pendingRequestId", self.source)
        self.assertIn("openAuthorization(task, retryDetail, this.pendingAuthorizationDecision)", self.source)
        self.assertIn("rememberAuthorizationDecision(approved)", self.source)
        self.assertIn("重试原授权", self.source)
        self.assertIn("重试原拒绝", self.source)
        self.assertIn("复用原 ID", self.source)

    def test_registered_mode_intent_uses_the_same_agent_request_flow(self) -> None:
        self.assertIn("const text: string = '将灯光控制模式切换为 ' + mode", self.source)
        self.assertIn("AgentClient.submitRequest(AgentClient.lightingDeviceId, text)", self.source)
        self.assertIn("this.handleSubmittedTask(task, '请求 Product Agent：' + text)", self.source)
        self.assertIn("this.modeCmdState !== 'SENDING' && this.modeCmdState !== 'UNKNOWN'", self.source)
        self.assertIn("this.requestModeSwitch(m)", self.source)
        self.assertIn("已注册的精确自然语言意图", self.readme)

    def test_agent_endpoint_and_token_are_deployment_injected(self) -> None:
        self.assertIn("AppStorage.get<string>(key)", self.source)
        self.assertIn("jbg.productAgent.baseUrl", self.source)
        self.assertIn("jbg.productAgent.apiToken", self.source)
        self.assertIn("'Authorization': 'Bearer ' + AgentClient.apiToken", self.source)
        self.assertNotIn("127.0.0.1", self.source)
        self.assertNotIn("localhost", self.source.lower())
        self.assertNotIn("GATEWAY_API_TOKEN", self.source)
        self.assertNotIn("JBG_GATEWAY_BASE_URL", self.source)

    def test_stage_entry_injects_only_product_agent_deployment_values(self) -> None:
        self.assertTrue(BUILD_SCRIPT.is_file())
        self.assertIn("ohos.permission.INTERNET", self.module_profile)
        for key in (
            "jbg.productAgent.baseUrl",
            "jbg.productAgent.apiToken",
            "jbg.productAgent.principal",
            "jbg.productAgent.lightingDeviceId",
            "jbg.productAgent.environmentDeviceId",
        ):
            self.assertIn(key, self.entry_ability)
        self.assertNotIn("GATEWAY_API_TOKEN", self.entry_ability)
        self.assertNotIn("JBG_GATEWAY_BASE_URL", self.entry_ability)
        self.assertNotIn("127.0.0.1", self.entry_ability)

    def test_deployment_values_persist_without_storing_the_token_in_preferences(self) -> None:
        self.assertIn("preferences.getPreferences", self.entry_ability)
        self.assertIn("jbg_product_agent_deployment", self.entry_ability)
        self.assertIn("asset.Tag.SECRET", self.entry_ability)
        self.assertIn("asset.Tag.IS_PERSISTENT", self.entry_ability)
        self.assertIn("asset.Accessibility.DEVICE_FIRST_UNLOCKED", self.entry_ability)
        self.assertIn("deploymentReady", self.entry_ability)
        self.assertNotIn("store.put('jbg.productAgent.apiToken'", self.entry_ability)

    def test_environment_profile_matches_draft_contract(self) -> None:
        self.assertIn("profile: 'environment'", self.source)
        self.assertIn("schema_version: '0.2-env-draft1'", self.source)
        self.assertIn("temperature < -40 || temperature > 125", self.source)
        self.assertIn("humidity < 0 || humidity > 100", self.source)
        self.assertIn("this.temperatureText", self.source)
        self.assertIn("this.humidityText", self.source)

    def test_build_notes_distinguish_software_and_device_evidence(self) -> None:
        self.assertIn("可独立执行 ArkTS 类型检查并生成 unsigned HAP", self.readme)
        self.assertIn("BUILD SUCCESSFUL", self.readme)
        self.assertIn("E1 软件构建证据", self.readme)
        self.assertIn("不证明签名、安装、真机网络", self.readme)
        self.assertIn("仍必须报告 `NOT_RUN`", self.readme)

    def test_voice_controller_keeps_agent_boundary_and_labels_mock_as_mock(self) -> None:
        self.assertIn("export enum VoiceState", self.voice_controller)
        for state in ("LISTENING_WAKEWORD", "LISTENING_COMMAND", "DISPATCHING", "ERROR"):
            self.assertIn(state, self.voice_controller)
        self.assertIn("VoiceCommandDispatcher", self.voice_controller)
        self.assertNotIn("@ohos.net.webSocket", self.voice_controller)
        self.assertNotIn("createWebSocket", self.voice_controller)
        self.assertIn("Mock 输入", self.source)
        self.assertIn("submitVoiceText(text)", self.source)


if __name__ == "__main__":
    unittest.main()
