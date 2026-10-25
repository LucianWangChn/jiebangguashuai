from __future__ import annotations

import tempfile
import unittest
import wave
from pathlib import Path

from voice.speech_tool import PRESET_SPEECH, SpeechTool


def fake_synthesizer(text: str, output: str) -> None:
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes((b"\x00\x00" * max(64, len(text) * 4)))


class SpeechToolTests(unittest.TestCase):
    def test_dynamic_text_is_cached_by_exact_content(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            tool = SpeechTool(Path(temporary), fake_synthesizer)
            first = tool.prepare("现在灯是开着的。")
            second = tool.prepare("现在灯是开着的。")
            other = tool.prepare("现在灯是关着的。")
            self.assertFalse(first.cache_hit)
            self.assertTrue(second.cache_hit)
            self.assertEqual(first.wav_path, second.wav_path)
            self.assertNotEqual(first.wav_path, other.wav_path)

    def test_preset_cache_is_bound_to_name_and_text_hash(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            tool = SpeechTool(Path(temporary), fake_synthesizer)
            first = tool.prepare_preset("confirm")
            second = tool.prepare_preset("confirm")
            self.assertEqual(first.text, PRESET_SPEECH["confirm"])
            self.assertFalse(first.cache_hit)
            self.assertTrue(second.cache_hit)
            self.assertIn("preset-confirm-", first.wav_path.name)

    def test_invalid_text_and_preset_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            tool = SpeechTool(Path(temporary), fake_synthesizer)
            with self.assertRaises(ValueError):
                tool.prepare("   ")
            with self.assertRaises(ValueError):
                tool.prepare("hello", preset="../bad")
            with self.assertRaises(KeyError):
                tool.prepare_preset("not-a-preset")


if __name__ == "__main__":
    unittest.main()