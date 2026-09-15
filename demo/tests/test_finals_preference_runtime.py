from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from demo.preference_memory import PreferenceMemory
from tools.finals_semantic_bridge import (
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
            self.assertIn("灯光模式 AUTO", describe_preferences(snapshot))
            self.assertIn("温度 26 °C", describe_preferences(snapshot))


if __name__ == "__main__":
    unittest.main()
