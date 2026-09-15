from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from voice.sis import (
    SisConfigurationError,
    SisSettings,
    decode_tts_payload,
    extract_asr_result,
    sis_close_wait_seconds,
    sis_vad_tail_ms,
)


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
            self.assertEqual(sis_vad_tail_ms(), 250)
            self.assertEqual(sis_close_wait_seconds(), 0.3)
        with patch.dict(os.environ, {"SIS_VAD_TAIL_MS": "199"}, clear=True):
            with self.assertRaises(SisConfigurationError):
                sis_vad_tail_ms()


if __name__ == "__main__":
    unittest.main()
