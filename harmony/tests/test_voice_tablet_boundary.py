"""静态边界：平板语音链路不得越过 Product Agent / 不得携带云端凭据。

这些断言只检查源码文本与工程元数据（E1 级），不代表真机麦克风、relay 或识别链路已验证。
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VOICE_DIR = ROOT / "harmony" / "entry" / "src" / "main" / "ets" / "voice"
PAGE = ROOT / "harmony" / "entry" / "src" / "main" / "ets" / "pages" / "index.ets"
MODULE_JSON = ROOT / "harmony" / "entry" / "src" / "main" / "module.json5"
STRING_JSON = ROOT / "harmony" / "entry" / "src" / "main" / "resources" / "base" / "element" / "string.json"

TABLET_VOICE_FILES = [
    "VoiceController.ets",
    "VoiceDeployment.ets",
    "MicrophonePermission.ets",
    "MicrophoneSource.ets",
    "RelayAsrClient.ets",
    "MicrophoneCommandRecognizer.ets",
    "WakeWordDetectors.ets",
    "RelayVoiceSession.ets",
    "SpeakerOutput.ets",
    "NativeKwsWakeWordDetector.ets",
]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _code_only(text: str) -> str:
    """剔除整行注释，只保留可执行代码行。

    注释里允许写“本文件不依赖 Gateway/IoTDA”这类声明；被禁的引用只针对代码。
    """
    return "\n".join(line for line in text.splitlines() if not line.strip().startswith("//"))


class TabletVoiceBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.voice_texts = {name: _read(VOICE_DIR / name) for name in TABLET_VOICE_FILES}
        cls.page = _read(PAGE)
        cls.module_json = _read(MODULE_JSON)
        cls.string_json = _read(STRING_JSON)

    def test_tablet_voice_files_exist(self):
        for name in TABLET_VOICE_FILES:
            self.assertTrue((VOICE_DIR / name).is_file(), f"missing {name}")

    def test_voice_never_carries_cloud_or_device_credentials(self):
        # VoiceController.ets 的注释里出现 Gateway 一词是为了声明“不依赖 Gateway”，
        # 因此只对新增实现文件检查禁用词。
        implementation = [n for n in TABLET_VOICE_FILES if n != "VoiceController.ets"]
        for name in implementation:
            text = _code_only(self.voice_texts[name])
            for forbidden in (
                "HUAWEICLOUD_SIS_AK",
                "HUAWEICLOUD_SIS_SK",
                "SIS_SDK_PATH",
                "Access Key",
                "iotda",
                "IoTDA",
                "mqtt",
                "MQTT",
                "/v1/commands",
                "Gateway",
                "GATEWAY_API_TOKEN",
            ):
                self.assertNotIn(forbidden, text, f"{name} 不得引用 {forbidden}")

    def test_voice_does_not_talk_http_or_gateway_directly(self):
        for name, text in self.voice_texts.items():
            self.assertNotIn("@ohos.net.http", text, f"{name} 不得直接发起 HTTP 请求")
            if name != "RelayAsrClient.ets":
                self.assertNotIn("@ohos.net.webSocket", text, f"只有 RelayAsrClient 可以建立 WebSocket")

    def test_relay_endpoint_and_token_come_only_from_deployment(self):
        deployment = self.voice_texts["VoiceDeployment.ets"]
        self.assertIn("jbg.voice.relayUrl", deployment)
        self.assertIn("jbg.voice.relayToken", deployment)
        self.assertIn("127.0.0.1", deployment)
        self.assertIn("localhost", deployment)
        self.assertIn("MIN_RELAY_TOKEN_LENGTH", deployment)
        for name, text in self.voice_texts.items():
            for literal in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text):
                self.assertEqual(literal, "127.0.0.1", f"{name} 硬编码了地址 {literal}")

    def test_loopback_relay_requires_explicit_tunnel_opt_in(self):
        """环回 relay 地址只有在部署层显式打开隧道开关时才被接受，默认必须拒绝。"""
        deployment = self.voice_texts["VoiceDeployment.ets"]
        self.assertIn("jbg.voice.tunneledRelay", deployment)
        self.assertIn("tunneledRelay", deployment)
        self.assertIn("if (!tunneled &&", deployment)
        # 开关缺省值是 false：未注入时环回地址依旧 fail closed。
        tunneled = deployment[deployment.index("private static tunneledRelay"):]
        self.assertIn("'false'", tunneled[:400])
        self.assertIn("=== 'true'", tunneled[:400])

    def test_pcm_contract_is_16k_mono_s16le(self):
        source = self.voice_texts["MicrophoneSource.ets"]
        self.assertIn("VOICE_SAMPLE_RATE: number = 16000", source)
        self.assertIn("audio.AudioChannel.CHANNEL_1", source)
        self.assertIn("audio.AudioSampleFormat.SAMPLE_FORMAT_S16LE", source)
        self.assertIn("SOURCE_TYPE_MIC", source)

    def test_token_is_never_logged(self):
        for name, text in self.voice_texts.items():
            self.assertNotIn("hilog", text, f"{name} 不得记录日志（避免泄露令牌）")
            self.assertNotIn("console.log", text, f"{name} 不得记录日志（避免泄露令牌）")

    def test_wake_word_is_explicit_and_fail_closed(self):
        detectors = self.voice_texts["WakeWordDetectors.ets"]
        self.assertIn("class ManualWakeWordDetector", detectors)
        self.assertIn("class UnavailableKwsWakeWordDetector", detectors)
        self.assertIn("armed", detectors)
        self.assertNotIn("sherpa", detectors.lower())

    def test_microphone_permission_declared_with_reason(self):
        self.assertIn("ohos.permission.MICROPHONE", self.module_json)
        self.assertIn("$string:microphone_reason", self.module_json)
        self.assertIn('"when": "inuse"', self.module_json)
        self.assertIn("microphone_reason", self.string_json)

    def test_page_routes_voice_text_through_agent_request_entry(self):
        for required in (
            "VoiceController",
            "RelayVoiceSession",
            "RelayWakeWordDetector",
            "RelayCommandRecognizer",
            "submitVoiceText",
            "VoiceCard",
            "DelegatingVoiceCommandDispatcher",
        ):
            self.assertIn(required, self.page, f"index.ets 必须接线 {required}")
        submit = self.page[self.page.index("private submitVoiceText"):]
        submit_body = submit[:submit.index("// ---------- 操作前置检查")]
        self.assertIn("AgentClient.submitRequest", submit_body)
        self.assertNotIn("/api/v1/requests", submit_body)
        self.assertIn("canOperate()", submit_body)

    def test_native_kws_runs_on_tablet_and_gates_pcm_transmission(self):
        """端侧离线 Native KWS：平板原生运行 sherpa-onnx KWS，命中前向电脑中继发送 0 字节 PCM。"""
        detector = self.voice_texts["NativeKwsWakeWordDetector.ets"]
        self.assertIn("KeywordSpotter", detector)
        self.assertIn("KWS_SAMPLE_RATE: number = 16000", detector)
        self.assertIn("sampleRate = KWS_SAMPLE_RATE", detector)
        self.assertIn("keywordsScore", detector)
        self.assertIn("KWS_KEYWORDS_SCORE: number = 2.0", detector)
        self.assertIn("KWS_KEYWORDS_THRESHOLD: number = 0.15", detector)
        self.assertIn("keywords-v2.txt", detector)
        self.assertIn("feedPcm", detector)

        session = self.voice_texts["RelayVoiceSession.ets"]
        self.assertIn("SessionPhase.WAIT_WAKE", session)
        self.assertIn("SessionPhase.COMMAND_ASR", session)
        self.assertIn("this.nativeKws.feedPcm(frame)", session)
        self.assertIn("this.relay.sendPcm(frame)", session)

        finals_relay = _read(ROOT / "voice" / "finals_relay.py")
        self.assertNotIn("KeywordSpotter", finals_relay)
        self.assertNotIn("WakeWordModel", finals_relay)

    def test_voice_action_skips_the_manual_tap_but_keeps_the_gate(self):
        """语音唤醒后的动作免二次确认，但仍然是同一条授权调用。"""
        self.assertIn("voiceAutoApprove", self.page)
        self.assertIn("confirmAutonomous()", self.page)
        authorize = self.page[self.page.index("private openAuthorization"):]
        body = authorize[:authorize.index("private handleSubmittedTask")]
        self.assertIn("this.voiceAutoApprove && retryDecision === null", body)
        self.assertIn("this.confirmAutonomous()", body)
        # 授权仍然走 Agent 的 authorizations 接口，没有被绕过。
        self.assertIn("AgentClient.authorize", self.page)

    def test_speaker_plays_relay_tts_audio(self):
        speaker = self.voice_texts["SpeakerOutput.ets"]
        self.assertIn("createAudioRenderer", speaker)
        self.assertIn("writeData", speaker)
        self.assertIn("SAMPLE_RATE_16000", speaker)
        self.assertIn("STREAM_USAGE_VOICE_ASSISTANT", speaker)

    def test_relay_audio_events_reach_the_session(self):
        client = self.voice_texts["RelayAsrClient.ets"]
        for event in ("audio_begin", "audio_end", "asr_result", "asr_ended"):
            self.assertIn(event, client)
        session = self.voice_texts["RelayVoiceSession.ets"]
        self.assertIn("onAudioBegin", session)
        self.assertIn("speak(", session)
        self.assertIn("audioReady", session)
        self.assertIn("speaker.prepare()", session)
        self.assertIn("playback_id", client)
        self.assertIn("class RelayWakeWordDetector", session)
        self.assertIn("class RelayCommandRecognizer", session)
        self.assertIn("triggerManualWake(): void", session)
        self.assertIn("this.session.triggerManualWake()", session)
        self.assertIn("manualWakeQueued", session)
        self.assertIn("if (!this.running)", session)

    def test_manual_wake_button_uses_the_same_voice_controller_path(self):
        self.assertIn("Button('按键唤醒小星（演示备用）')", self.page)
        self.assertIn('private triggerManualWake(): void', self.page)
        self.assertIn('controller.simulateWakeWord()', self.page)
        self.assertIn("VoiceState.LISTENING_WAKEWORD", self.page)
        controller = self.voice_texts["VoiceController.ets"]
        self.assertIn("this.wakeWordDetector.trigger()", controller)


if __name__ == "__main__":
    unittest.main()
