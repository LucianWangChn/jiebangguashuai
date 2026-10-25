"""Credential-free Huawei SIS streaming ASR and TTS adapters."""

from __future__ import annotations

import base64
import os
import re
import sys
import threading
import wave
from dataclasses import dataclass
from typing import Any, Callable


class SisConfigurationError(ValueError):
    """Raised before an outbound request when voice configuration is incomplete."""


def _bounded_float_from_environment(name: str, default: float, minimum: float, maximum: float) -> float:
    """Read a safe tuning value without letting an invalid shell setting reach the SDK."""
    raw = os.getenv(name, str(default)).strip()
    try:
        value = float(raw)
    except ValueError as exc:
        raise SisConfigurationError(f"{name} must be a number") from exc
    if not minimum <= value <= maximum:
        raise SisConfigurationError(f"{name} must be between {minimum} and {maximum}")
    return value


def sis_vad_tail_ms() -> int:
    """Return the post-speech wait for cloud endpointing, in milliseconds.

    This is how long SIS waits after the last speech before it closes the
    utterance. The original 350 ms desktop prototype value was shortened to
    250 ms for responsiveness, but a live tablet run then truncated a naturally
    spoken ``帮我把灯打开`` into ``帮我把灯``: the pause after 灯 was long enough
    for the service to finalize early. 1200 ms gives ordinary spoken commands
    room for a mid-sentence pause; it intentionally trades roughly half a
    second of response latency for fewer premature cut-offs.
    """
    return round(_bounded_float_from_environment("SIS_VAD_TAIL_MS", 1200, 200, 2_000))


def sis_close_wait_seconds() -> float:
    """Return the local SDK close wait after SIS has sent END."""
    return _bounded_float_from_environment("SIS_CLOSE_WAIT_SECONDS", 0.3, 0.2, 2.0)


@dataclass(frozen=True)
class SisSettings:
    """Runtime-only SIS settings; values are never serialized or logged."""

    access_key: str
    secret_key: str
    project_id: str
    region: str
    endpoint: str

    @classmethod
    def from_environment(cls) -> "SisSettings":
        access_key = os.getenv("HUAWEICLOUD_SIS_AK", "").strip()
        secret_key = os.getenv("HUAWEICLOUD_SIS_SK", "").strip()
        project_id = os.getenv("HUAWEICLOUD_SIS_PROJECT_ID", os.getenv("PROJECT_ID", "")).strip()
        region = os.getenv("HUAWEICLOUD_SIS_REGION", os.getenv("SIS_REGION", "")).strip()
        endpoint = os.getenv("HUAWEICLOUD_SIS_ENDPOINT", "").strip()
        if not endpoint and region:
            endpoint = f"sis-ext.{region}.myhuaweicloud.com"
        missing = [
            name
            for name, value in (
                ("HUAWEICLOUD_SIS_AK", access_key),
                ("HUAWEICLOUD_SIS_SK", secret_key),
                ("HUAWEICLOUD_SIS_PROJECT_ID or PROJECT_ID", project_id),
                ("HUAWEICLOUD_SIS_REGION or SIS_REGION", region),
            )
            if not value
        ]
        if missing:
            raise SisConfigurationError("missing SIS environment: " + ", ".join(missing))
        if not re.fullmatch(r"[a-z]+-[a-z]+-\d+", region):
            raise SisConfigurationError("SIS region has an invalid format")
        return cls(access_key, secret_key, project_id, region, endpoint)


def _sdk() -> tuple[Any, Any, Any, Any]:
    """Load Huawei's WebSocket SDK lazily, so local unit tests need no SDK."""
    optional_path = os.getenv("SIS_SDK_PATH", "").strip()
    if optional_path and optional_path not in sys.path:
        sys.path.insert(0, optional_path)
    try:
        from huaweicloud_sis.bean.callback import RasrCallBack
        from huaweicloud_sis.bean.rasr_request import RasrRequest
        from huaweicloud_sis.bean.sis_config import SisConfig
        from huaweicloud_sis.client.rasr_client import RasrClient
    except ImportError as exc:  # pragma: no cover - depends on local setup
        raise SisConfigurationError(
            "Huawei SIS WebSocket SDK is unavailable; set SIS_SDK_PATH or install "
            "the official huaweicloud-python-sdk-sis package."
        ) from exc
    return RasrCallBack, RasrRequest, SisConfig, RasrClient


VoiceEventSink = Callable[[dict[str, Any]], None]

# The vendor ``RasrClient.send_audio(data, byte_len=4000, sleep_time=0.06)``
# splits every call into 4000-byte slices and sleeps 60 ms after each slice; the
# SDK documentation recommends 2000-20000 byte slices. Feeding one 40 ms /
# 1280-byte frame per call therefore costs 60 ms of sleep for 40 ms of audio
# (~0.67x realtime), which starves the cloud session and makes the relay apply
# backpressure that the tablet answers by dropping frames. Accumulating frames
# into exact multiples of the vendor slice size amortises the same sleep to
# ~2x realtime without changing a single audio byte that reaches SIS.
SIS_AUDIO_SLICE_BYTES: int = 4000
SIS_AUDIO_FLUSH_BYTES: int = 8000


def extract_asr_result(message: Any) -> tuple[str, bool]:
    """Normalize SIS REST-style and streaming-ASR result payloads.

    Streaming RASR places text at ``segments[].result.text`` instead of the
    short-text API's top-level ``result.text``. The relay exposes only the
    normalized text and final flag, never cloud trace IDs or raw callbacks.
    """
    if not isinstance(message, dict):
        return "", False
    result = message.get("result")
    if isinstance(result, dict):
        return str(result.get("text", "")).strip(), bool(result.get("is_final", False))
    segments = message.get("segments")
    if not isinstance(segments, list):
        return "", False
    texts: list[str] = []
    final = False
    for segment in segments:
        if not isinstance(segment, dict):
            continue
        segment_result = segment.get("result")
        if isinstance(segment_result, dict):
            text = str(segment_result.get("text", "")).strip()
            if text:
                texts.append(text)
        final = final or bool(segment.get("is_final", False))
    return "".join(texts), final


class SisAsrSession:
    """One cloud ASR session, configured for 16 kHz Mandarin command speech."""

    def __init__(self, settings: SisSettings, emit: VoiceEventSink) -> None:
        self._settings = settings
        self._emit = emit
        self._client: Any | None = None
        self._closed = False
        self._lock = threading.Lock()
        self._buffer = bytearray()

    def open(self) -> None:
        with self._lock:
            if self._client is not None:
                raise RuntimeError("SIS session is already open")
            callback_base, request_type, config_type, client_type = _sdk()
            emit = self._emit

            class Callback(callback_base):
                def on_open(self) -> None:
                    emit({"type": "cloud_connected"})

                def on_start(self, _message: str) -> None:
                    emit({"type": "asr_started"})

                def on_response(self, message: dict[str, Any]) -> None:
                    text, final = extract_asr_result(message)
                    emit({"type": "asr_result", "text": text, "final": final})

                def on_end(self, _message: str) -> None:
                    emit({"type": "asr_ended"})

                def on_close(self) -> None:
                    emit({"type": "cloud_closed"})

                def on_error(self, error: Any) -> None:
                    # SIS errors may include request metadata; never echo credentials.
                    emit({"type": "asr_error", "error": type(error).__name__})

                def on_event(self, event: str) -> None:
                    emit({"type": "asr_event", "event": event})

            config = config_type()
            config.set_connect_timeout(12)
            config.set_read_timeout(12)
            # The vendor WebSocket client blocks close() for this duration.
            # A short value keeps a completed conversational turn responsive.
            config.set_connect_lost_timeout(sis_close_wait_seconds())
            client = client_type(
                ak=self._settings.access_key,
                sk=self._settings.secret_key,
                use_aksk=True,
                region=self._settings.region,
                project_id=self._settings.project_id,
                callback=Callback(),
                config=config,
                service_endpoint="wss://" + self._settings.endpoint,
            )
            request = request_type("pcm16k16bit", "chinese_16k_general")
            request.set_add_punc("yes")
            request.set_vad_tail(sis_vad_tail_ms())
            request.set_interim_results("yes")
            request.set_max_seconds(30)
            client.continue_stream_connect(request)
            client.send_start()
            self._client = client
            self._buffer = bytearray()

    def send_pcm16le(self, audio: bytes) -> None:
        if not audio:
            return
        with self._lock:
            if self._client is None or self._closed:
                raise RuntimeError("SIS session is not open")
            pending = self._buffer
            pending += audio
            while len(pending) >= SIS_AUDIO_FLUSH_BYTES:
                block = bytes(pending[:SIS_AUDIO_FLUSH_BYTES])
                del pending[:SIS_AUDIO_FLUSH_BYTES]
                self._client.send_audio(block)

    def finish(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            client, self._client = self._client, None
            remainder = bytes(self._buffer)
            self._buffer = bytearray()
        if client is not None:
            try:
                # The tail of the utterance must reach SIS before END, otherwise
                # the final word can be missing from the transcript.
                if remainder:
                    client.send_audio(remainder)
                client.send_end()
            finally:
                client.close()


def synthesize_wav(text: str, output_path: str) -> None:
    """Create one spoken response using SIS short-text REST TTS.

    Retained for callers that explicitly subscribe to the ``stts`` service. The
    live conversational path should use :func:`synthesize_realtime_wav`.
    """
    if not text.strip():
        raise ValueError("TTS text must not be empty")
    settings = SisSettings.from_environment()
    optional_path = os.getenv("SIS_SDK_PATH", "").strip()
    if optional_path and optional_path not in sys.path:
        sys.path.insert(0, optional_path)
    try:
        from huaweicloud_sis.bean.sis_config import SisConfig
        from huaweicloud_sis.bean.tts_request import TtsCustomRequest
        from huaweicloud_sis.client.tts_client import TtsCustomizationClient
    except ImportError as exc:  # pragma: no cover - depends on local setup
        raise SisConfigurationError("Huawei SIS WebSocket SDK is unavailable") from exc
    config = SisConfig()
    config.set_connect_timeout(12)
    config.set_read_timeout(12)
    client = TtsCustomizationClient(
        settings.access_key, settings.secret_key, settings.region, settings.project_id, sis_config=config
    )
    request = TtsCustomRequest(text)
    request.set_property("chinese_xiaoyan_common")
    request.set_audio_format("wav")
    request.set_sample_rate("16000")
    request.set_saved(True)
    request.set_saved_path(output_path)
    client.get_ttsc_response(request)


def synthesize_realtime_pcm(text: str) -> bytes:
    """Synthesize one reply with SIS RTTS and return raw 16 kHz mono PCM.

    RTTS is a separate SIS subservice from short-text REST TTS. Callers that
    stream the reply to the tablet need the PCM itself, so the WAV writer below
    is a thin container around this function.
    """
    if not text.strip():
        raise ValueError("TTS text must not be empty")
    settings = SisSettings.from_environment()
    optional_path = os.getenv("SIS_SDK_PATH", "").strip()
    if optional_path and optional_path not in sys.path:
        sys.path.insert(0, optional_path)
    try:
        from huaweicloud_sis.bean.callback import RttsCallBack
        from huaweicloud_sis.bean.rtts_request import RttsRequest
        from huaweicloud_sis.bean.sis_config import SisConfig
        from huaweicloud_sis.client.rtts_client import RttsClient
    except ImportError as exc:  # pragma: no cover - depends on local setup
        raise SisConfigurationError("Huawei SIS WebSocket SDK is unavailable") from exc

    chunks: list[bytes] = []
    errors: list[str] = []

    class Callback(RttsCallBack):
        def on_response(self, data: bytes) -> None:
            chunks.append(data)

        def on_response_subtitle(self, _subtitle: Any) -> None:
            # Subtitle delivery was not requested; override the SDK base method
            # so a server-side optional subtitle cannot turn a valid synthesis
            # into a callback exception.
            return

        def on_error(self, error: Any) -> None:
            # The SDK passes service errors as JSON text. Keep only the code so
            # diagnostics cannot leak signed request metadata.
            match = re.search(r'"error_code"\s*:\s*"([A-Za-z0-9.]+)"', str(error))
            errors.append(match.group(1) if match else type(error).__name__)

    config = SisConfig()
    config.set_connect_timeout(12)
    config.set_read_timeout(12)
    # RttsClient waits for the WebSocket worker when closing. The service has
    # already delivered END by then, so a bounded sub-second value avoids the
    # SDK's default fixed post-audio pause.
    config.set_connect_lost_timeout(sis_close_wait_seconds())
    config.set_websocket_wait_time(20)
    client = RttsClient(
        ak=settings.access_key,
        sk=settings.secret_key,
        use_aksk=True,
        region=settings.region,
        project_id=settings.project_id,
        callback=Callback(),
        config=config,
        service_endpoint="wss://" + settings.endpoint,
    )
    request = RttsRequest(text)
    request.set_audio_format("pcm")
    request.set_sample_rate("16000")
    request.set_property("chinese_xiaoyan_common")
    client.synthesis(request)
    if errors:
        raise RuntimeError("SIS RTTS service error: " + errors[0])
    if not chunks:
        raise RuntimeError("SIS RTTS returned no audio")
    return b"".join(chunks)


def synthesize_realtime_wav(text: str, output_path: str) -> None:
    """Synthesize one reply with SIS RTTS and save standard 16 kHz mono WAV."""
    pcm = synthesize_realtime_pcm(text)
    with wave.open(output_path, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(pcm)


def decode_tts_payload(result: dict[str, Any]) -> bytes:
    """Small pure helper for callers that choose not to persist TTS audio."""
    return base64.b64decode(str(result["result"]["data"]))
