"""Command-line SIS TTS helper; credentials stay in the invoking environment."""

from __future__ import annotations

import argparse

from voice.sis import SisConfigurationError, synthesize_realtime_wav


def main() -> int:
    parser = argparse.ArgumentParser(description="synthesize one XiaoXing reply with Huawei SIS")
    parser.add_argument("--text", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        synthesize_realtime_wav(args.text, args.output)
    except SisConfigurationError as exc:
        print("SIS_TTS=BLOCKED " + str(exc))
        return 2
    except Exception as exc:
        # Do not print SDK request details: those can include signing metadata.
        print("SIS_TTS=FAIL " + type(exc).__name__)
        return 1
    print("SIS_TTS=PASS output=" + args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
