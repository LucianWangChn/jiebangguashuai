"""Local keyword spotting for the 「小星」 wake word.

Design intent (product requirement): a small model on the local side listens for
「小星」 and *only* a hit opens the Huawei SIS cloud ASR session. Ordinary room
noise therefore never reaches the cloud, and the user never has to press a button
to start speaking.

The model needs a CPython build that can load the sherpa-onnx extension. The
relay's own interpreter is an MSYS2 mingw build whose extension suffix does not
match PyPI's win_amd64 wheels, so the wake-aware relay runs under the separate
`.local/kws-venv` (CPython 3.11 + sherpa-onnx 1.9.30, which still bundles
onnxruntime.dll). See `voice/README.md`.

Nothing here talks to the cloud and nothing here is device-specific: it turns
16 kHz mono S16LE PCM into a keyword string or an empty string.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2

DEFAULT_MODEL_DIR = Path(".local") / "models" / "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"

# The zh-en KWS model is trained on a BPE vocabulary in which 「小星」 is written
# as this token sequence. It stays overridable so a retrained or re-tokenized
# model needs no code change.
DEFAULT_KEYWORDS = "x iǎo x īng @小星"
KEYWORDS_ENVIRONMENT = "JBG_WAKE_KEYWORDS"
SCORE_ENVIRONMENT = "JBG_WAKE_SCORE"
THRESHOLD_ENVIRONMENT = "JBG_WAKE_THRESHOLD"
MODEL_DIR_ENVIRONMENT = "JBG_WAKE_MODEL_DIR"
WAKE_MODE_ENVIRONMENT = "VOICE_WAKE_MODE"


class WakeWordUnavailable(RuntimeError):
    """Raised when the wake model or runtime is missing, before any audio flows."""


def wake_mode() -> str:
    """Return ``required``, ``off`` or ``auto``.

    ``auto`` (the default) requires the wake word whenever a usable model is
    present and falls back to the previous "open the cloud session immediately"
    behaviour otherwise, so a missing model degrades loudly instead of silently
    listening to the whole room.
    """
    value = os.getenv(WAKE_MODE_ENVIRONMENT, "auto").strip().lower()
    if value not in ("auto", "required", "off"):
        raise WakeWordUnavailable("%s must be auto, required or off" % WAKE_MODE_ENVIRONMENT)
    return value


def _bounded(name: str, default: float, low: float, high: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise WakeWordUnavailable("%s must be a number" % name) from exc
    if not low <= value <= high:
        raise WakeWordUnavailable("%s must be between %s and %s" % (name, low, high))
    return value


def resolve_model_dir(repo_root: Path) -> Path:
    override = os.getenv(MODEL_DIR_ENVIRONMENT, "").strip()
    if override:
        return Path(override)
    return repo_root / DEFAULT_MODEL_DIR


def _required_files(model_dir: Path) -> dict[str, Path]:
    """Locate the files the keyword spotter needs, tolerating name variants."""
    if not model_dir.is_dir():
        raise WakeWordUnavailable("wake model directory is missing: %s" % model_dir)

    def first(*patterns: str) -> Path | None:
        for pattern in patterns:
            hits = sorted(model_dir.glob(pattern))
            if hits:
                return hits[0]
        return None

    found = {
        "tokens": first("tokens.txt"),
        "encoder": first("*encoder*.onnx"),
        "decoder": first("*decoder*.onnx"),
        "joiner": first("*joiner*.onnx"),
    }
    missing = [name for name, path in found.items() if path is None]
    if missing:
        raise WakeWordUnavailable("wake model is incomplete at %s: missing %s"
                                  % (model_dir, ", ".join(missing)))
    return {name: path for name, path in found.items() if path is not None}


def _keywords_file(repo_root: Path, keywords: str) -> Path:
    """Materialize the keyword line where the spotter can open it.

    The path is derived from the keyword text so two different keywords do not
    silently share the same file.
    """
    import hashlib

    target_dir = repo_root / ".local" / "models"
    target_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(keywords.encode("utf-8")).hexdigest()[:12]
    path = target_dir / ("keywords-%s.txt" % digest)
    if not path.is_file() or path.read_text(encoding="utf-8").strip() != keywords:
        path.write_text(keywords + "\n", encoding="utf-8")
    return path


class WakeWordModel:
    """Shared, lazily built keyword spotter; one stream per audio session."""

    def __init__(self, repo_root: Path, keywords: str | None = None) -> None:
        try:
            import sherpa_onnx
        except ImportError as exc:  # pragma: no cover - depends on the interpreter
            raise WakeWordUnavailable(
                "sherpa-onnx is unavailable; start the relay with the CPython KWS venv"
            ) from exc

        self.model_dir = resolve_model_dir(repo_root)
        files = _required_files(self.model_dir)
        self.keywords = (keywords or os.getenv(KEYWORDS_ENVIRONMENT, "").strip() or DEFAULT_KEYWORDS)
        # sherpa's C++ layer requires a keywords *file*; it refuses an empty path,
        # so the line is materialized next to the model in the ignored .local area.
        self.keywords_file = _keywords_file(repo_root, self.keywords)
        self.spotter: Any = sherpa_onnx.KeywordSpotter(
            tokens=str(files["tokens"]),
            encoder=str(files["encoder"]),
            decoder=str(files["decoder"]),
            joiner=str(files["joiner"]),
            keywords_file=str(self.keywords_file),
            num_threads=2,
            # Must stay an int: this release's Python layer forwards it to a C++
            # constructor that rejects 16000.0 with an incompatible-argument error.
            sample_rate=SAMPLE_RATE,
            keywords_score=_bounded(SCORE_ENVIRONMENT, 1.5, 0.0, 10.0),
            keywords_threshold=_bounded(THRESHOLD_ENVIRONMENT, 0.25, 0.0, 1.0),
            provider="cpu",
        )

    def open_stream(self, keywords: str | None = None) -> "WakeWordStream":
        return WakeWordStream(self, keywords or self.keywords)


class WakeWordStream:
    """Per-connection streaming state; feed PCM, get the keyword or an empty string."""

    def __init__(self, model: WakeWordModel, keywords: str) -> None:
        import numpy

        self._numpy = numpy
        self._model = model
        self._stream: Any = model.spotter.create_stream(keywords)

    def feed(self, pcm16le: bytes) -> str:
        if not pcm16le:
            return ""
        samples = self._numpy.frombuffer(pcm16le, dtype=self._numpy.int16)
        if samples.size == 0:
            return ""
        self._stream.accept_waveform(
            SAMPLE_RATE, samples.astype(self._numpy.float32) / 32768.0
        )
        spotter = self._model.spotter
        while spotter.is_ready(self._stream):
            spotter.decode_stream(self._stream)
        result = spotter.get_result(self._stream)
        if result:
            # Start the next utterance from a clean state so a second 「小星」 is
            # detected on its own rather than on the tail of the first one.
            self.reset()
        return result or ""

    def reset(self) -> None:
        self._model.spotter.reset_stream(self._stream)


def load_model(repo_root: Path) -> tuple[WakeWordModel | None, str]:
    """Return (model, mode) honouring VOICE_WAKE_MODE and failing closed on 'required'."""
    mode = wake_mode()
    if mode == "off":
        return None, "off"
    try:
        return WakeWordModel(repo_root), "required"
    except WakeWordUnavailable as exc:
        if mode == "required":
            raise
        return None, "off (%s)" % exc


def _self_test(repo_root: Path, wav_paths: list[str]) -> int:
    """Run local WAV fixtures through the spotter: positives must hit, negatives must not.

    Every fixture is followed by trailing silence because that is what the live
    stream looks like: the tablet keeps sending frames, so the decoder always sees
    silence after the word. A bare 1 s 「小星」 clip is otherwise missed purely
    because the clip ends before the decoder can settle.
    """
    import wave

    model = WakeWordModel(repo_root)
    print("model dir :", model.model_dir)
    print("keywords  :", model.keywords)
    tail_silence = b"\x00" * int(SAMPLE_RATE * BYTES_PER_SAMPLE * 1.5)
    failures = 0
    for path in wav_paths:
        with wave.open(path, "rb") as wav:
            channels = wav.getnchannels()
            width = wav.getsampwidth()
            rate = wav.getframerate()
            frames = wav.readframes(wav.getnframes())
        if channels != 1 or width != BYTES_PER_SAMPLE or rate != SAMPLE_RATE:
            print("  skip (needs 16 kHz mono 16-bit):", path)
            continue
        stream = model.open_stream()
        hits = []
        data = frames + tail_silence
        step = SAMPLE_RATE // 10 * BYTES_PER_SAMPLE  # 100 ms
        for offset in range(0, len(data), step):
            found = stream.feed(data[offset:offset + step])
            if found:
                hits.append(found)
        name = os.path.basename(path)
        expect_hit = name.startswith("wake_")
        ok = bool(hits) == expect_hit
        if not ok:
            failures += 1
        print("  %-22s expect_hit=%-5s hits=%-10s %s"
              % (name, expect_hit, hits or "none", "PASS" if ok else "FAIL"))
    print("WAKE_SELF_TEST_%s failures=%d" % ("PASS" if failures == 0 else "FAIL", failures))
    return 1 if failures else 0


if __name__ == "__main__":
    import sys

    root = Path(__file__).resolve().parents[1]
    raise SystemExit(_self_test(root, sys.argv[1:]))
