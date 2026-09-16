from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from demo.preference_memory import PreferenceMemory
from tools.finals_semantic_bridge import (
    build_preference_application,
    classify_preference_text,
    describe_preferences,
    parse_preference_updates,
    seed_default_preferences,
)


class FinalsPreferenceRuntimeTests(unittest.TestCase):
    def test_extracts_temperature_brightness_curtain_and_auto_lighting(self) -> None:
        updates = parse_preference_updates("记住，我喜欢自动灯光，亮度65%，窗帘拉开，空调26度。")
        self.assertEqual(updates["preferred_light_mode"], "AUTO")
        self.assertEqual(updates["preferred_light_brightness"], "65%")
        self.assertEqual(updates["preferred_curtain_position"], "OPEN")
        self.assertEqual(updates["preferred_temperature"], "26 °C")

    def test_temperature_and_brightness_are_bounded(self) -> None:
        self.assertNotIn("preferred_temperature", parse_preference_updates("记住温度喜欢45度"))
        self.assertEqual(
            parse_preference_updates("记住温度喜欢23.5℃")["preferred_temperature"],
            "23.5 °C",
        )
        self.assertEqual(
            parse_preference_updates("记住灯光亮度100%")["preferred_light_brightness"],
            "100%",
        )

    def test_curtain_positions_are_deterministic(self) -> None:
        self.assertEqual(
            parse_preference_updates("记住窗帘半开")["preferred_curtain_position"],
            "HALF",
        )
        self.assertEqual(
            parse_preference_updates("记住窗帘关上")["preferred_curtain_position"],
            "CLOSED",
        )

    def test_classifies_write_query_apply_and_homecoming(self) -> None:
        self.assertEqual(classify_preference_text("记住我喜欢自动灯光"), "write")
        self.assertEqual(classify_preference_text("你还记得我的习惯吗"), "query")
        self.assertEqual(classify_preference_text("按我的习惯来"), "apply")
        self.assertEqual(classify_preference_text("我马上回家"), "apply")
        self.assertIsNone(classify_preference_text("帮我开灯"))

    def test_seeded_values_survive_reopen_and_have_stable_summary(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "preferences.json"
            memory = PreferenceMemory(path)
            snapshot = seed_default_preferences(memory)
            self.assertEqual(snapshot.preferred_light_mode, "AUTO")
            self.assertEqual(snapshot.preferred_light_brightness, "65%")
            self.assertEqual(snapshot.preferred_curtain_position, "OPEN")
            self.assertEqual(snapshot.preferred_temperature, "26 °C")
            reopened = PreferenceMemory(path)
            summary = describe_preferences(reopened.snapshot())
            self.assertIn("灯光模式 AUTO", summary)
            self.assertIn("灯光亮度 65%", summary)
            self.assertIn("窗帘 打开", summary)
            self.assertIn("空调温度 26 °C", summary)

    def test_apply_plan_separates_real_capability_from_remembered_future_capabilities(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            memory = PreferenceMemory(Path(temporary) / "preferences.json")
            snapshot = seed_default_preferences(memory)
            applied, deferred = build_preference_application(snapshot)
            self.assertEqual(applied, ["灯光模式 AUTO"])
            self.assertIn("灯光亮度 65%", deferred)
            self.assertIn("窗帘 打开", deferred)
            self.assertIn("空调温度 26 °C", deferred)


if __name__ == "__main__":
    unittest.main()
