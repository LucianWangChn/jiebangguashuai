"""Local and opt-in live checks for the Huawei SIS voice path."""

from __future__ import annotations

import argparse
import os
import sys
import time

from voice.sis import SisAsrSession, SisConfigurationError, SisSettings


def main() -> int:
    parser = argparse.ArgumentParser(description="check Huawei SIS voice configuration")
    parser.add_argument("--cloud", action="store_true", help="open a real ASR session and send 100 ms of silence")
    args = parser.parse_args()
    try:
        settings = SisSettings.from_environment()
    except SisConfigurationError as exc:
        print("SIS_CONFIG=FAIL " + str(exc))
        return 2
    print("SIS_CONFIG=PASS region=" + settings.region + " endpoint=" + settings.endpoint)
    if not args.cloud:
        return 0
    started = False

    def emit(event: dict[str, object]) -> None:
        nonlocal started
        if event.get("type") == "asr_started":
            started = True

    session = SisAsrSession(settings, emit)
    try:
        session.open()
        session.send_pcm16le(b"\x00" * 3200)
        session.finish()
        time.sleep(0.5)
    except Exception as exc:
        print("SIS_CLOUD=FAIL " + type(exc).__name__)
        return 1
    print("SIS_CLOUD=" + ("PASS" if started else "FAIL"))
    return 0 if started else 1


if __name__ == "__main__":
    raise SystemExit(main())
