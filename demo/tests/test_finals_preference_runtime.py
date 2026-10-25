from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from demo.preference_memory import PreferenceMemory
from tools.finals_semantic_bridge import (
    FinalsAgentProxy,
    classify_preference_text,
    describe_preferences,
    parse_preference_updates,
)


class FinalsPreferenceRuntimeTests(unittest.TestCase):
    def test_extracts_temperature_and_auto_lighting(self) -> None:
        updates = parse_preference_updates("记住，我晚上喜欢自动灯光，温度喜欢26度。")
        self.assertEqual(updates["preferred_light_mode"], "AUTO")
        self.assertEqual(updates["preferred_temperature"], "26 °C")

    def test_temperature_is_bounded(self) -> None:
        self.assertNotIn("preferred_temperature", parse_preference_updates("记住温度喜欢45度"))
        self.assertEqual(
            parse_preference_updates("记住温度喜欢23.5℃")["preferred_temperature"],
            "23.5 °C",
        )

    def test_first_final_scope_keeps_only_temperature_and_light_mode(self) -> None:
        updates = parse_preference_updates("\u8bb0\u4f4f\u706f\u5149\u7528\u8fdc\u7a0b\u6a21\u5f0f\uff0c\u7a97\u5e18\u534a\u5f00")
        self.assertEqual(updates["preferred_light_mode"], "REMOTE")
        self.assertNotIn("preferred_curtain_position", updates)

    def test_classifies_write_query_and_apply(self) -> None:
        self.assertEqual(classify_preference_text("记住我喜欢自动灯光"), "write")
        self.assertEqual(classify_preference_text("你还记得我的习惯吗"), "query")
        self.assertEqual(classify_preference_text("按我的习惯来"), "apply")
        self.assertIsNone(classify_preference_text("帮我开灯"))

    def test_saved_values_survive_reopen_and_have_stable_summary(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "preferences.json"
            memory = PreferenceMemory(path)
            for key, value in parse_preference_updates("记住自动灯光，温度26度").items():
                memory.set(key, value)
            reopened = PreferenceMemory(path)
            snapshot = reopened.snapshot()
            self.assertEqual(snapshot.preferred_light_mode, "AUTO")
            self.assertEqual(snapshot.preferred_temperature, "26 °C")
            self.assertIn("自动灯光 开启", describe_preferences(snapshot))
            self.assertIn("温度 26 °C", describe_preferences(snapshot))


    def test_apply_auto_preference_enables_agent_autonomy_not_device_auto(self) -> None:
        class DummyDeepSeek:
            pass

        class RecordingProxy(FinalsAgentProxy):
            def __init__(self, memory: PreferenceMemory) -> None:
                super().__init__("http://agent.invalid", DummyDeepSeek(), "token", memory)  # type: ignore[arg-type]
                self.calls: list[tuple[str, str, dict | None]] = []

            def _http(self, method: str, path: str, body: dict | None = None) -> tuple[int, str]:
                self.calls.append((method, path, body))
                if path == "/api/v1/autonomy":
                    return 200, '{"running":true,"enabled":true,"autonomy":"ENABLED","availability":"ONLINE","subscription_active":true}'
                raise AssertionError(f"unexpected path: {path}")

        with tempfile.TemporaryDirectory() as temporary:
            memory = PreferenceMemory(Path(temporary) / "preferences.json")
            memory.set("preferred_light_mode", "AUTO")
            proxy = RecordingProxy(memory)
            status, raw = proxy.submit_request({"request_id": "pref-1", "device_id": "room_node_01", "text": "按我的习惯来"})
            self.assertEqual(status, 200)
            self.assertEqual(proxy.calls, [("POST", "/api/v1/autonomy", {"enabled": True})])
            self.assertNotIn("切换到 AUTO 模式", raw)
            self.assertIn("Agent 自动灯光", raw)

    def test_apply_remote_preference_disables_agent_autonomy(self) -> None:
        class DummyDeepSeek:
            pass

        class RecordingProxy(FinalsAgentProxy):
            def __init__(self, memory: PreferenceMemory) -> None:
                super().__init__("http://agent.invalid", DummyDeepSeek(), "token", memory)  # type: ignore[arg-type]
                self.calls: list[tuple[str, str, dict | None]] = []

            def _http(self, method: str, path: str, body: dict | None = None) -> tuple[int, str]:
                self.calls.append((method, path, body))
                return 200, '{"running":true,"enabled":false,"autonomy":"SUSPENDED","availability":"ONLINE","subscription_active":false}'

        with tempfile.TemporaryDirectory() as temporary:
            memory = PreferenceMemory(Path(temporary) / "preferences.json")
            memory.set("preferred_light_mode", "REMOTE")
            proxy = RecordingProxy(memory)
            status, _raw = proxy.submit_request({"request_id": "pref-2", "text": "按我的习惯来"})
            self.assertEqual(status, 200)
            self.assertEqual(proxy.calls, [("POST", "/api/v1/autonomy", {"enabled": False})])


if __name__ == "__main__":
    unittest.main()
