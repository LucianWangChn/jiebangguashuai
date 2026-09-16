"""Warm the fixed XiaoXing finals replies into the relay TTS cache."""

from __future__ import annotations

from voice.relay import REPO_ROOT, TtsCache
from voice.sis import synthesize_realtime_pcm


PHRASES = (
    "我在",
    "已开灯",
    "正在启动码道",
    "欢迎回家，已按你的习惯启用灯光自动模式。亮度百分之六十五、空调二十六度、窗帘打开的目标也已载入。",
)


def main() -> int:
    cache = TtsCache(REPO_ROOT)
    for phrase in PHRASES:
        pcm = cache.get(phrase)
        if pcm is None:
            pcm = synthesize_realtime_pcm(phrase)
            cache.put(phrase, pcm)
            status = "MISS"
        else:
            status = "HIT"
        print(f"TTS_PREFETCH {status} text={phrase!r} bytes={len(pcm)}")
    print("FINALS_TTS_READY")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
