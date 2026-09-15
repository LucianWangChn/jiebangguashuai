"""Send a known WAV fixture through SIS streaming ASR without exposing credentials."""

from __future__ import annotations

import argparse
import audioop
import json
import time
import wave
from pathlib import Path

from voice.sis import SisAsrSession, SisSettings


def pcm16_mono_16k(path: Path) -> bytes:
    with wave.open(str(path), "rb") as source:
        pcm = source.readframes(source.getnframes())
        rate = source.getframerate()
        width = source.getsampwidth()
        channels = source.getnchannels()
    if channels not in (1, 2):
        raise ValueError("only mono or stereo WAV input is supported")
    if channels == 2:
        pcm = audioop.tomono(pcm, width, 0.5, 0.5)
    if width != 2:
        pcm = audioop.lin2lin(pcm, width, 2)
    if rate != 16000:
        pcm, _ = audioop.ratecv(pcm, 2, 1, rate, 16000, None)
    return pcm


def main() -> int:
    parser = argparse.ArgumentParser(description="real SIS streaming-ASR WAV verification")
    parser.add_argument("--wav", required=True, type=Path)
    parser.add_argument("--expect", action="append", default=[], help="required final text; repeat if segmented")
    args = parser.parse_args()
    pcm = pcm16_mono_16k(args.wav)
    events: list[dict[str, object]] = []
    session = SisAsrSession(SisSettings.from_environment(), events.append)
    session.open()
    for offset in range(0, len(pcm), 3200):  # exactly 100 ms at 16 kHz PCM16 mono
        session.send_pcm16le(pcm[offset : offset + 3200])
        time.sleep(0.1)
    time.sleep(2.0)  # lets cloud VAD finish before explicit END
    session.finish()
    finals = [
        str(event["text"])
        for event in events
        if event.get("type") == "asr_result" and event.get("final") and event.get("text")
    ]
    if args.expect and finals != args.expect:
        print("SIS_ASR_TEXT=FAIL finals=" + json.dumps(finals, ensure_ascii=True))
        return 1
    if not finals:
        print("SIS_ASR_TEXT=FAIL no final text")
        return 1
    print("SIS_ASR_TEXT=PASS finals=" + json.dumps(finals, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
