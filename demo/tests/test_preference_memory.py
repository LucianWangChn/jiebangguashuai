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
            memory.set("preferred_temperature", "26 °C")
            memory.set("preferred_light_mode", "柔和")
            reopened = PreferenceMemory(path)
            self.assertEqual(reopened.get("preferred_temperature"), "26 °C")
            self.assertEqual(reopened.get("preferred_light_mode"), "柔和")
            self.assertIsNone(reopened.get("preferred_curtain_position"))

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
