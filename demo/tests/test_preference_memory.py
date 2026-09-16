from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from demo.preference_memory import PreferenceMemory, PreferenceValidationError


class PreferenceMemoryTests(unittest.TestCase):
    def test_values_survive_reopen_and_other_keys_remain_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "preferences.json"
            memory = PreferenceMemory(path)
            self.assertIsNone(memory.snapshot().preferred_temperature)
            memory.set_many(
                {
                    "preferred_temperature": "26 °C",
                    "preferred_light_mode": "AUTO",
                    "preferred_light_brightness": "65%",
                    "preferred_curtain_position": "OPEN",
                }
            )
            reopened = PreferenceMemory(path)
            self.assertEqual(reopened.get("preferred_temperature"), "26 °C")
            self.assertEqual(reopened.get("preferred_light_mode"), "AUTO")
            self.assertEqual(reopened.get("preferred_light_brightness"), "65%")
            self.assertEqual(reopened.get("preferred_curtain_position"), "OPEN")

    def test_old_three_key_store_is_migrated_in_memory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "preferences.json"
            path.write_text(
                '{"preferred_temperature":"25 °C","preferred_light_mode":"REMOTE","preferred_curtain_position":null}',
                encoding="utf-8",
            )
            memory = PreferenceMemory(path)
            self.assertEqual(memory.get("preferred_temperature"), "25 °C")
            self.assertEqual(memory.get("preferred_light_mode"), "REMOTE")
            self.assertIsNone(memory.get("preferred_light_brightness"))

    def test_invalid_key_value_and_schema_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "preferences.json"
            memory = PreferenceMemory(path)
            with self.assertRaises(PreferenceValidationError):
                memory.set("favorite_color", "蓝")
            with self.assertRaises(PreferenceValidationError):
                memory.set("preferred_temperature", " ")
            path.write_text('{"unexpected": "value"}', encoding="utf-8")
            with self.assertRaises(PreferenceValidationError):
                PreferenceMemory(path)


if __name__ == "__main__":
    unittest.main()
