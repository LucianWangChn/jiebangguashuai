"""Real XiaoXing desktop loop: local neural KWS, SIS ASR, and SIS RTTS."""

from __future__ import annotations

import argparse
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np

from voice.conversation import ConversationClient, ConversationTurn
from voice.sis import SisAsrSession, SisSettings
from voice.speech_tool import PRESET_SPEECH, SpeechTool

ROOT = Path(__file__).resolve().parents[1]
# The newer Chinese-English model keeps the always-on KWS footprint at the
# same 3M-parameter scale, while providing a short chunk-8 streaming variant.
# It is deliberately not replaced by a desktop-size ASR model: this component
# is intended to move to an OpenHarmony tablet native bridge later.
DEFAULT_MODEL_DIR = ROOT / ".local" / "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"
DEFAULT_RUNTIME_DIR = ROOT / ".local" / "voice-runtime"
SAMPLE_RATE = 16_000
KWS_BLOCK_SAMPLES = 1280
ASR_BLOCK_SAMPLES = 640

def _sherpa() -> Any:
    optional_path = Path(__import__("os").environ.get("SHERPA_ONNX_PATH", ROOT / ".local" / "sherpa"))
    if optional_path.is_dir() and str(optional_path) not in sys.path:
        sys.path.insert(0, str(optional_path))
    try:
        import sherpa_onnx
    except ImportError as exc:  # pragma: no cover - depends on local model setup
        raise RuntimeError("sherpa-onnx is unavailable; install it outside Git or set SHERPA_ONNX_PATH") from exc
    return sherpa_onnx


def ensure_keyword_file(runtime_dir: Path, model_dir: Path) -> Path:
    """Create the model-tokenized, only-allowed wake phrase in ignored storage."""
    runtime_dir.mkdir(parents=True, exist_ok=True)
    keyword_file = runtime_dir / f"xiaoxing-{model_dir.name}-keywords.txt"
    # Partial pinyin tokens are verified against this model's tokens.txt.
    keyword_file.write_text("x iǎo x īng x iǎo x īng #0.25 @小星小星\n", encoding="utf-8")
    return keyword_file


def create_keyword_spotter(model_dir: Path, runtime_dir: Path) -> Any:
    if not model_dir.is_dir():
        raise RuntimeError(f"KWS model directory is missing: {model_dir}")
    sherpa_onnx = _sherpa()
    keyword_file = ensure_keyword_file(runtime_dir, model_dir)
    is_2025_model = (model_dir / "encoder-epoch-13-avg-2-chunk-8-left-64.int8.onnx").is_file()
    if is_2025_model:
        encoder = model_dir / "encoder-epoch-13-avg-2-chunk-8-left-64.int8.onnx"
        decoder = model_dir / "decoder-epoch-13-avg-2-chunk-8-left-64.onnx"
        joiner = model_dir / "joiner-epoch-13-avg-2-chunk-8-left-64.int8.onnx"
    else:
        # Preserve an explicit fallback for prior local installations; it is
        # not the default because it has the older chunk-16 model.
        encoder = model_dir / "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"
        decoder = model_dir / "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"
        joiner = model_dir / "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx"
    return sherpa_onnx.KeywordSpotter(
        tokens=str(model_dir / "tokens.txt"),
        encoder=str(encoder),
        decoder=str(decoder),
        joiner=str(joiner),
        keywords_file=str(keyword_file),
        num_threads=2,
        # Tuned only against the supplied Windows-synthesized fixture. Real-user
        # false accepts/rejects must be measured before changing these values.
        keywords_score=1.5,
        keywords_threshold=0.25,
    )


def detect_wake_in_wav(spotter: Any, wav_path: Path) -> list[str]:
    """Deterministically verify the exact KWS model on one mono 16-bit WAV."""
    with wave.open(str(wav_path), "rb") as source:
        if source.getnchannels() != 1 or source.getsampwidth() != 2:
            raise ValueError("KWS fixture must be mono 16-bit WAV")
        samples = np.frombuffer(source.readframes(source.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        rate = source.getframerate()
    stream = spotter.create_stream()
    stream.accept_waveform(rate, samples)
    stream.accept_waveform(rate, np.zeros(int(rate * 0.8), dtype=np.float32))
    stream.input_finished()
    detected: list[str] = []
    while spotter.is_ready(stream):
        spotter.decode_stream(stream)
        result = spotter.get_result(stream)
        if result:
            detected.append(result)
            spotter.reset_stream(stream)
    return detected


def wait_for_wake(spotter: Any) -> None:
    try:
        import sounddevice as sd
    except ImportError as exc:  # pragma: no cover - depends on host setup
        raise RuntimeError("sounddevice is unavailable; install the microphone runtime first") from exc
    stream = spotter.create_stream()
    with sd.RawInputStream(
        samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=KWS_BLOCK_SAMPLES
    ) as microphone:
        import winsound

        winsound.MessageBeep(winsound.MB_OK)
        print("STATE=LOCAL_KWS_LISTENING keyword=\\u5c0f\\u661f\\u5c0f\\u661f cloud_audio=false")
        while True:
            raw, overflowed = microphone.read(KWS_BLOCK_SAMPLES)
            if overflowed:
                print("KWS_AUDIO_OVERFLOW=true")
            samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            stream.accept_waveform(SAMPLE_RATE, samples)
            while spotter.is_ready(stream):
                spotter.decode_stream(stream)
                result = spotter.get_result(stream)
                if result:
                    spotter.reset_stream(stream)
                    winsound.MessageBeep(winsound.MB_ICONASTERISK)
                    print("KWS_WAKE=PASS keyword=" + result.encode("unicode_escape").decode("ascii"))
                    return


def open_sis_session() -> tuple[SisAsrSession, list[dict[str, object]]]:
    events: list[dict[str, object]] = []
    session = SisAsrSession(SisSettings.from_environment(), events.append)
    session.open()
    return session, events


def listen_with_sis(max_seconds: int, session: SisAsrSession | None = None, events: list[dict[str, object]] | None = None) -> str:
    """Stream microphone PCM to SIS only after the local KWS has fired."""
    try:
        import sounddevice as sd
    except ImportError as exc:  # pragma: no cover - depends on host setup
        raise RuntimeError("sounddevice is unavailable; install the microphone runtime first") from exc
    if session is None or events is None:
        session, events = open_sis_session()
    deadline = time.monotonic() + max_seconds
    try:
        with sd.RawInputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=ASR_BLOCK_SAMPLES
        ) as microphone:
            while time.monotonic() < deadline:
                raw, overflowed = microphone.read(ASR_BLOCK_SAMPLES)
                if overflowed:
                    print("SIS_AUDIO_OVERFLOW=true")
                session.send_pcm16le(bytes(raw))
                finals = [
                    str(event["text"])
                    for event in events
                    if event.get("type") == "asr_result" and event.get("final") and event.get("text")
                ]
                if finals:
                    return "".join(finals)
    finally:
        session.finish()
    return ""


def confirmation_decision(text: str) -> str:
    normalized = text.replace("。", "").replace("，", "").strip()
    if "取消" in normalized or "不用" in normalized:
        return "cancel"
    if "确认" in normalized:
        return "confirm"
    return "timeout"


def _speak_turn(turn: ConversationTurn, speech_tool: SpeechTool) -> None:
    """Play one trusted conversation result through the Speech Tool."""
    text = turn.speech
    if not text:
        status = turn.status
        text = "已经处理好了。" if status == "SUCCESS" else "这次没有得到可确认的结果。"
    preset = turn.speech_preset
    if preset and PRESET_SPEECH.get(preset) == text:
        speech_tool.speak(text, preset=preset)
    else:
        speech_tool.speak(text)


def _deny_best_effort(conversation: ConversationClient, request_id: str) -> None:
    try:
        conversation.authorize(request_id, False)
    except Exception:
        # No approval was sent, so local cancellation speech remains truthful.
        pass


def run_once(
    spotter: Any,
    runtime_dir: Path,
    command_seconds: int,
    conversation: ConversationClient | None = None,
    speech_tool: SpeechTool | None = None,
) -> None:
    wait_for_wake(spotter)
    print("STATE=SIS_ASR_CONNECTING")
    session, events = open_sis_session()
    print("STATE=SIS_ASR_READY")
    speech = speech_tool or SpeechTool(runtime_dir / "speech")
    speech.speak(PRESET_SPEECH["awake"], preset="awake")
    command = listen_with_sis(command_seconds, session, events)
    if not command:
        speech.speak(PRESET_SPEECH["retry"], preset="retry")
        return
    print("SIS_COMMAND=" + command.encode("unicode_escape").decode("ascii"))

    client = conversation
    try:
        client = client or ConversationClient.from_environment()
        turn = client.submit(command)
    except Exception as exc:
        print("CONVERSATION_ERROR=" + type(exc).__name__)
        speech.speak(PRESET_SPEECH["network_error"], preset="network_error")
        return

    print("AGENT_STATUS=" + turn.status)
    _speak_turn(turn, speech)
    if not turn.needs_authorization:
        return

    # Only side-effecting Product Agent tasks ask for a second confirmation turn.
    decision = confirmation_decision(listen_with_sis(6))
    if decision == "confirm":
        try:
            final_turn = client.authorize(turn.request_id, True)
            print("AGENT_AUTH_STATUS=" + final_turn.status)
            _speak_turn(final_turn, speech)
        except Exception as exc:
            print("AUTHORIZATION_ERROR=" + type(exc).__name__)
            speech.speak(PRESET_SPEECH["network_error"], preset="network_error")
    elif decision == "cancel":
        _deny_best_effort(client, turn.request_id)
        speech.speak(PRESET_SPEECH["cancelled"], preset="cancelled")
    else:
        _deny_best_effort(client, turn.request_id)
        speech.speak(PRESET_SPEECH["confirm_timeout"], preset="confirm_timeout")

def main() -> int:
    parser = argparse.ArgumentParser(description="XiaoXing: local KWS -> SIS ASR -> SIS RTTS")
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--runtime-dir", type=Path, default=DEFAULT_RUNTIME_DIR)
    parser.add_argument("--fixture", type=Path, help="verify local KWS against a WAV; no microphone or cloud")
    parser.add_argument("--command-seconds", type=int, default=12)
    args = parser.parse_args()
    print("STATE=BOOT_LOADING_LOCAL_KWS")
    spotter = create_keyword_spotter(args.model_dir, args.runtime_dir)
    print("STATE=LOCAL_KWS_MODEL_READY")
    if args.fixture:
        detected = detect_wake_in_wav(spotter, args.fixture)
        if "小星小星" not in detected:
            print("KWS_FIXTURE=FAIL detected=" + repr(detected))
            return 1
        print("KWS_FIXTURE=PASS keyword=\\u5c0f\\u661f\\u5c0f\\u661f")
        return 0
    speech_tool = SpeechTool(args.runtime_dir / "speech")
    threading.Thread(target=speech_tool.prefetch, daemon=True).start()
    run_once(spotter, args.runtime_dir, args.command_seconds, speech_tool=speech_tool)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
