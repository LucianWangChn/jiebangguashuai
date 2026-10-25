from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from voice.sis import (
    SIS_AUDIO_FLUSH_BYTES,
    SIS_AUDIO_SLICE_BYTES,
    SisAsrSession,
    SisConfigurationError,
    SisSettings,
    decode_tts_payload,
    extract_asr_result,
    sis_close_wait_seconds,
    sis_vad_tail_ms,
)


class _RecordingClient:
    """Stand-in for RasrClient that records how the audio was batched."""

    def __init__(self) -> None:
        self.blocks: list[int] = []
        self.ended = False
        self.closed = False

    def send_audio(self, data: bytes) -> None:
        self.blocks.append(len(data))

    def send_end(self) -> None:
        self.ended = True

    def close(self) -> None:
        self.closed = True


class SisAudioBatchingTests(unittest.TestCase):
    def _session(self, client: _RecordingClient) -> SisAsrSession:
        settings = SisSettings("ak", "sk", "project", "cn-north-4", "sis-ext.cn-north-4.myhuaweicloud.com")
        session = SisAsrSession(settings, lambda _event: None)
        session._client = client  # noqa: SLF001 - the tests drive the send path only
        return session

    def test_frames_are_batched_to_vendor_slice_multiples(self) -> None:
        client = _RecordingClient()
        session = self._session(client)
        frame = bytes(1280)  # 40 ms at 16 kHz mono 16-bit
        for _ in range(SIS_AUDIO_FLUSH_BYTES // len(frame) + 1):
            session.send_pcm16le(frame)
        self.assertEqual(client.blocks, [SIS_AUDIO_FLUSH_BYTES])
        self.assertEqual(client.blocks[0] % SIS_AUDIO_SLICE_BYTES, 0)

    def test_finish_flushes_the_tail_before_end(self) -> None:
        client = _RecordingClient()
        session = self._session(client)
        session.send_pcm16le(bytes(1280))
        self.assertEqual(client.blocks, [])
        session.finish()
        self.assertEqual(client.blocks, [1280])
        self.assertTrue(client.ended)
        self.assertTrue(client.closed)

    def test_send_after_finish_fails_closed(self) -> None:
        client = _RecordingClient()
        session = self._session(client)
        session.finish()
        with self.assertRaises(RuntimeError):
            session.send_pcm16le(bytes(1280))


class SisSettingsTests(unittest.TestCase):
    def test_missing_values_fail_without_exposing_values(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(SisConfigurationError) as raised:
                SisSettings.from_environment()
        self.assertIn("HUAWEICLOUD_SIS_AK", str(raised.exception))

    def test_endpoint_defaults_from_region(self) -> None:
        environment = {
            "HUAWEICLOUD_SIS_AK": "ak-test",
            "HUAWEICLOUD_SIS_SK": "sk-test",
            "HUAWEICLOUD_SIS_PROJECT_ID": "project-test",
            "HUAWEICLOUD_SIS_REGION": "cn-north-4",
        }
        with patch.dict(os.environ, environment, clear=True):
            settings = SisSettings.from_environment()
        self.assertEqual(settings.endpoint, "sis-ext.cn-north-4.myhuaweicloud.com")

    def test_tts_payload_decode(self) -> None:
        self.assertEqual(decode_tts_payload({"result": {"data": "aGVsbG8="}}), b"hello")

    def test_streaming_asr_segment_payload_is_normalized(self) -> None:
        self.assertEqual(
            extract_asr_result(
                {"segments": [{"is_final": True, "result": {"text": "小星小星。"}}]}
            ),
            ("小星小星。", True),
        )

    def test_latency_tunables_have_safe_defaults_and_reject_unsafe_vad(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(sis_vad_tail_ms(), 1200)
            self.assertEqual(sis_close_wait_seconds(), 0.3)
        with patch.dict(os.environ, {"SIS_VAD_TAIL_MS": "199"}, clear=True):
            with self.assertRaises(SisConfigurationError):
                sis_vad_tail_ms()


if __name__ == "__main__":
    unittest.main()
