"""Low-latency speech presentation tool for the finals conversation loop.

The LLM decides *what* should be said.  This module owns only *how* that text
becomes audio.  Fixed latency-critical prompts are named and prefetched; dynamic
LLM replies are cached by exact text hash so repeated replies do not require a
second SIS RTTS call.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from voice.sis import synthesize_realtime_wav


DEFAULT_SPEECH_DIR = Path(__file__).resolve().parents[1] / ".local" / "voice-runtime" / "speech"

# These are interaction-protocol prompts, not business answers. Keeping them
# deterministic avoids an LLM + TTS round trip on the latency-critical path.
PRESET_SPEECH: dict[str, str] = {
    "awake": "我在，请说。",
    "confirm": "这个操作需要确认，要执行吗？",
    "cancelled": "已取消。",
    "confirm_timeout": "没有收到确认，本次操作已取消。",
    "retry": "我没有听清，请再说一次。",
    "network_error": "当前连接不稳定，请稍后再试。",
}


@dataclass(frozen=True)
class SpeechArtifact:
    text: str
    wav_path: Path
    cache_hit: bool
    preset: str | None


class SpeechTool:
    """SIS RTTS-backed speech tool with deterministic local caching."""

    def __init__(
        self,
        runtime_dir: Path = DEFAULT_SPEECH_DIR,
        synthesizer: Callable[[str, str], None] = synthesize_realtime_wav,
    ) -> None:
        self.runtime_dir = Path(runtime_dir)
        self.synthesizer = synthesizer

    @staticmethod
    def _validate_text(text: str) -> str:
        normalized = text.strip()
        if not normalized:
            raise ValueError("speech text must not be empty")
        if len(normalized) > 500:
            raise ValueError("speech text must be at most 500 characters")
        return normalized

    @staticmethod
    def _safe_preset(name: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", name):
            raise ValueError("invalid speech preset name")
        return name

    @staticmethod
    def _digest(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def _path(self, text: str, preset: str | None) -> Path:
        digest = self._digest(text)
        if preset:
            return self.runtime_dir / f"preset-{self._safe_preset(preset)}-{digest[:16]}.wav"
        return self.runtime_dir / f"dynamic-{digest}.wav"

    def prepare(self, text: str, *, preset: str | None = None) -> SpeechArtifact:
        text = self._validate_text(text)
        target = self._path(text, preset)
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        if target.is_file() and target.stat().st_size > 44:
            return SpeechArtifact(text=text, wav_path=target, cache_hit=True, preset=preset)

        temporary = target.with_suffix(".partial.wav")
        temporary.unlink(missing_ok=True)
        try:
            self.synthesizer(text, str(temporary))
            if not temporary.is_file() or temporary.stat().st_size <= 44:
                raise RuntimeError("SIS RTTS did not produce a valid WAV")
            temporary.replace(target)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        return SpeechArtifact(text=text, wav_path=target, cache_hit=False, preset=preset)

    def prepare_preset(self, name: str) -> SpeechArtifact:
        if name not in PRESET_SPEECH:
            raise KeyError(f"unknown speech preset: {name}")
        return self.prepare(PRESET_SPEECH[name], preset=name)

    def prefetch(self, presets: Mapping[str, str] | None = None) -> list[SpeechArtifact]:
        values = PRESET_SPEECH if presets is None else dict(presets)
        artifacts: list[SpeechArtifact] = []
        for name, text in values.items():
            artifacts.append(self.prepare(text, preset=name))
        return artifacts

    def play(self, artifact: SpeechArtifact) -> None:
        """Desktop-only playback helper; tablet integration may stream the WAV instead."""
        try:
            import winsound
        except ImportError as exc:  # pragma: no cover - Windows finals host
            raise RuntimeError("winsound playback is only available on Windows") from exc
        winsound.PlaySound(str(artifact.wav_path), winsound.SND_FILENAME)

    def speak(self, text: str, *, preset: str | None = None, playback: bool = True) -> SpeechArtifact:
        artifact = self.prepare(text, preset=preset)
        if playback:
            self.play(artifact)
        return artifact