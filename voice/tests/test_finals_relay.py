from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from voice.finals_relay import _speak_pcm
from voice.relay import TtsCache


class _FakeWebSocket:
    def __init__(self) -> None:
        self.sent: list[str | bytes] = []

    async def send(self, value: str | bytes) -> None:
        self.sent.append(value)


class FinalsRelayReplyTests(unittest.TestCase):
    def test_tts_waits_for_tablet_ready_before_sending_pcm(self) -> None:

        async def check() -> None:
            cache = TtsCache(Path(tempfile.mkdtemp()))
            cache.put("已开灯。", b"\x01\x02" * 160)
            websocket = _FakeWebSocket()
            ready = asyncio.Event()
            task = asyncio.create_task(_speak_pcm(websocket, cache, "已开灯。", "p1", ready))
            await asyncio.sleep(0)
            self.assertEqual(len(websocket.sent), 1)
            self.assertEqual(json.loads(str(websocket.sent[0]))["type"], "audio_begin")
            ready.set()
            await task
            self.assertTrue(any(isinstance(item, bytes) for item in websocket.sent))
            self.assertEqual(json.loads(str(websocket.sent[-1]))["type"], "audio_end")

        asyncio.run(check())


if __name__ == "__main__":
    unittest.main()
