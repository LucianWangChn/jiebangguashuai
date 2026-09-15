from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]
VOICE = ROOT / "harmony" / "entry" / "src" / "main" / "ets" / "voice" / "VoiceController.ets"


class VoiceControllerContractTests(unittest.TestCase):
    def test_voice_controller_keeps_device_boundary_clean(self):
        text = VOICE.read_text(encoding="utf-8")
        assert "Gateway" in text
        assert "device command" in text
        assert "Authorization" not in text
        assert "MockWakeWordDetector" in text
        assert "DelegatingVoiceCommandDispatcher" in text
        assert "submitNaturalLanguage" not in text

    def test_voice_controller_has_expected_state_machine(self):
        text = VOICE.read_text(encoding="utf-8")
        for state in (
            "IDLE",
            "LISTENING_WAKEWORD",
            "AWAKE",
            "LISTENING_COMMAND",
            "RECOGNIZING",
            "DISPATCHING",
            "ERROR",
        ):
            assert state in text


if __name__ == "__main__":
    unittest.main()
