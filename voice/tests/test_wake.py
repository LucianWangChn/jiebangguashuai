"""Unit tests for the local wake-word layer and the relay's TTS cache.

The keyword spotter itself needs the (Git-ignored) model and a CPython build that
can load sherpa-onnx, so those cases skip unless the model is installed; the
configuration, fail-closed behaviour and caching logic are tested unconditionally.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from voice.relay import TtsCache
from voice.wake import (
    DEFAULT_KEYWORDS,
    WakeWordModel,
    WakeWordUnavailable,
    _keywords_file,
    _required_files,
    load_model,
    resolve_model_dir,
    wake_mode,
)


class WakeConfigurationTests(unittest.TestCase):
    def test_model_dir_defaults_and_can_be_overridden(self) -> None:
        root = Path("C:/repo")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(resolve_model_dir(root), root / ".local" / "models" /
                             "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20")
        with patch.dict(os.environ, {"JBG_WAKE_MODEL_DIR": "D:/models/kws"}, clear=True):
            self.assertEqual(resolve_model_dir(root), Path("D:/models/kws"))

    def test_wake_mode_rejects_unknown_values(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(wake_mode(), "auto")
        with patch.dict(os.environ, {"VOICE_WAKE_MODE": "REQUIRED"}, clear=True):
            self.assertEqual(wake_mode(), "required")
        with patch.dict(os.environ, {"VOICE_WAKE_MODE": "maybe"}, clear=True):
            with self.assertRaises(WakeWordUnavailable):
                wake_mode()

    def test_missing_model_fails_closed_only_when_required(self) -> None:
        root = Path(tempfile.mkdtemp())
        with patch.dict(os.environ, {"VOICE_WAKE_MODE": "required"}, clear=True):
            with self.assertRaises(WakeWordUnavailable):
                load_model(root)
        with patch.dict(os.environ, {}, clear=True):
            model, state = load_model(root)
        self.assertIsNone(model)
        self.assertTrue(state.startswith("off ("), state)
        with patch.dict(os.environ, {"VOICE_WAKE_MODE": "off"}, clear=True):
            model, state = load_model(root)
        self.assertIsNone(model)
        self.assertEqual(state, "off")

    def test_incomplete_model_directory_is_rejected(self) -> None:
        root = Path(tempfile.mkdtemp())
        model_dir = root / "model"
        model_dir.mkdir()
        (model_dir / "tokens.txt").write_text("<blk> 0\n", encoding="utf-8")
        (model_dir / "encoder.onnx").write_bytes(b"x")
        with self.assertRaises(WakeWordUnavailable) as raised:
            _required_files(model_dir)
        self.assertIn("decoder", str(raised.exception))
        self.assertIn("joiner", str(raised.exception))

    def test_keywords_are_materialized_for_the_spotter(self) -> None:
        root = Path(tempfile.mkdtemp())
        path = _keywords_file(root, DEFAULT_KEYWORDS)
        self.assertTrue(path.is_file())
        self.assertEqual(path.read_text(encoding="utf-8").strip(), DEFAULT_KEYWORDS)
        # A different keyword gets a different file rather than silently reusing one.
        other = _keywords_file(root, "x iǎo x īng @小星小星")
        self.assertNotEqual(path, other)


class TtsCacheTests(unittest.TestCase):
    def test_round_trip_and_empty_payload_rejection(self) -> None:
        root = Path(tempfile.mkdtemp())
        cache = TtsCache(root)
        self.assertIsNone(cache.get("好的"))
        cache.put("好的", b"\x00\x01" * 160)
        self.assertEqual(cache.get("好的"), b"\x00\x01" * 160)
        cache.put("空的", b"")
        self.assertIsNone(cache.get("空的"))

    def test_cache_paths_do_not_collide(self) -> None:
        cache = TtsCache(Path(tempfile.mkdtemp()))
        cache.put("开灯", b"a" * 8)
        cache.put("关灯", b"b" * 8)
        self.assertEqual(cache.get("开灯"), b"a" * 8)
        self.assertEqual(cache.get("关灯"), b"b" * 8)


class WakeModelIntegrationTests(unittest.TestCase):
    """Runs only where the KWS model and a sherpa-capable interpreter are present."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = Path(__file__).resolve().parents[2]
        try:
            cls.model = WakeWordModel(cls.repo)
        except WakeWordUnavailable as exc:
            raise unittest.SkipTest("wake model unavailable: %s" % exc)

    def _fixture(self, name: str) -> bytes:
        import wave

        path = self.repo / ".local" / "tts" / name
        if not path.is_file():
            raise unittest.SkipTest("fixture missing: %s" % path)
        with wave.open(str(path), "rb") as wav:
            return wav.readframes(wav.getnframes())

    def _detect(self, pcm: bytes) -> bool:
        stream = self.model.open_stream()
        tail = b"\x00" * (16000 * 2 * 3 // 2)
        data = pcm + tail
        step = 1600 * 2
        for offset in range(0, len(data), step):
            if stream.feed(data[offset:offset + step]):
                return True
        return False

    def test_wake_word_fixture_triggers_and_negatives_do_not(self) -> None:
        self.assertTrue(self._detect(self._fixture("wake_xiaoxing.wav")))
        self.assertFalse(self._detect(self._fixture("neg_weather.wav")))
        self.assertFalse(self._detect(self._fixture("neg_command.wav")))


if __name__ == "__main__":
    unittest.main()
