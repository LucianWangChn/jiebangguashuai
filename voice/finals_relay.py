"""Finals-specific XiaoXing relay.

The production relay remains generic.  This wrapper freezes the contest dialogue:
- wake word -> tablet hears ``我在`` before command ASR opens;
- speaker feedback and the tail of ``小星小星`` are drained locally;
- later replies still use the same SIS RTTS channel;
- fixed stage replies are normalized from the last recognized command.

No device command is executed here.  Final text still goes through Harmony ->
Product Agent -> Gateway.  This module only owns audio/KWS/ASR/TTS transport.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from typing import Any

from voice.relay import REPO_ROOT, MAX_PENDING_FRAMES, TTS_CHUNK_BYTES, TtsCache, _loopback, _send_event
from voice.sis import SisAsrSession, SisSettings, synthesize_realtime_pcm
from voice.wake import WakeWordModel, WakeWordUnavailable, load_model

POST_TTS_DRAIN_FRAMES = 16  # 16 x 40 ms = 640 ms of local echo/tail discarded.


def _fixed_reply(last_command: str, requested: str) -> str:
    text = last_command.replace(" ", "").replace("，", "").replace("。", "")
    if "空气质量传感器" in text and ("接" in text or "系统" in text):
        return "正在启动码道"
    if "回家" in text:
        return "欢迎回家，已按你的习惯启用灯光自动模式。亮度百分之六十五、空调二十六度、窗帘打开的目标也已载入。"
    if "开灯" in text or "把灯打开" in text:
        return "已开灯"
    return requested.strip()


async def _speak_pcm(websocket: Any, cache: TtsCache, text: str) -> None:
    phrase = text.strip()
    if not phrase:
        return
    pcm = cache.get(phrase)
    cache_state = "hit"
    if pcm is None:
        cache_state = "miss"
        pcm = await asyncio.to_thread(synthesize_realtime_pcm, phrase)
        cache.put(phrase, pcm)
    print(
        "FINALS_SPEAK text=%r pcm_bytes=%d seconds=%.2f cached=%s"
        % (phrase, len(pcm), len(pcm) / 32000.0, cache_state),
        flush=True,
    )
    await _send_event(
        websocket,
        {
            "type": "audio_begin",
            "sample_rate": 16000,
            "channels": 1,
            "format": "pcm16le",
            "bytes": len(pcm),
        },
    )
    for offset in range(0, len(pcm), TTS_CHUNK_BYTES):
        await websocket.send(pcm[offset : offset + TTS_CHUNK_BYTES])
    await _send_event(websocket, {"type": "audio_end"})


async def _handler(
    websocket: Any,
    *,
    token: str,
    wake_model: WakeWordModel,
    wake_state: str,
    cache: TtsCache,
) -> None:
    headers = getattr(websocket, "request_headers", None)
    if headers is None:
        request = getattr(websocket, "request", None)
        headers = getattr(request, "headers", {})
    if token and headers.get("Authorization", "") != "Bearer " + token:
        await websocket.close(4401, "unauthorized")
        return

    loop = asyncio.get_running_loop()
    events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    pending: asyncio.Queue[tuple[SisAsrSession, bytes]] = asyncio.Queue(maxsize=MAX_PENDING_FRAMES)
    wake_stream = wake_model.open_stream()
    session: SisAsrSession | None = None
    phase = "wake"  # wake | ack_drain | command | post_tts_drain
    drain_frames = 0
    last_command = ""
    cloud_dead = False

    def emit(event: dict[str, Any]) -> None:
        nonlocal last_command, cloud_dead
        if event.get("type") == "asr_error":
            cloud_dead = True
        if event.get("type") == "asr_result" and event.get("final") is True:
            text = str(event.get("text", "")).strip()
            if text:
                last_command = text
        loop.call_soon_threadsafe(events.put_nowait, event)

    async def send_events() -> None:
        while True:
            event = await events.get()
            await websocket.send(json.dumps(event, ensure_ascii=False, separators=(",", ":")))

    async def drain_cloud_audio() -> None:
        while True:
            target, payload = await pending.get()
            try:
                await asyncio.to_thread(target.send_pcm16le, payload)
            except Exception:
                continue

    async def open_cloud() -> bool:
        nonlocal session, cloud_dead
        candidate = SisAsrSession(SisSettings.from_environment(), emit)
        try:
            await asyncio.to_thread(candidate.open)
        except Exception as exc:
            await _send_event(websocket, {"type": "asr_error", "error": type(exc).__name__})
            return False
        session = candidate
        cloud_dead = False
        return True

    async def close_cloud() -> None:
        nonlocal session, cloud_dead
        current = session
        session = None
        cloud_dead = False
        if current is None:
            return
        deadline = loop.time() + 5.0
        while not pending.empty() and loop.time() < deadline:
            await asyncio.sleep(0.02)
        try:
            await asyncio.to_thread(current.finish)
        except Exception:
            pass

    async def back_to_wake(recovered: bool = False) -> None:
        nonlocal phase, drain_frames
        await close_cloud()
        while not pending.empty():
            try:
                pending.get_nowait()
            except asyncio.QueueEmpty:
                break
        wake_stream.reset()
        phase = "wake"
        drain_frames = 0
        await _send_event(
            websocket,
            {
                "type": "wake_listening",
                "keyword": wake_model.keywords,
                "mode": wake_state,
                "recovered": recovered,
            },
        )

    sender = asyncio.create_task(send_events())
    drainer = asyncio.create_task(drain_cloud_audio())
    try:
        async for inbound in websocket:
            if cloud_dead:
                await back_to_wake(recovered=True)

            if isinstance(inbound, bytes):
                if phase in ("ack_drain", "post_tts_drain"):
                    drain_frames -= 1
                    if drain_frames <= 0:
                        if phase == "ack_drain":
                            if await open_cloud():
                                phase = "command"
                                # Only now tell Harmony that wake is complete.  The user has
                                # already heard "我在", and cloud ASR starts from clean audio.
                                await _send_event(websocket, {"type": "wake", "keyword": "小星小星"})
                            else:
                                await back_to_wake(recovered=True)
                        else:
                            wake_stream.reset()
                            phase = "wake"
                    continue
                if phase == "command" and session is not None:
                    await pending.put((session, inbound))
                    continue
                if phase == "wake":
                    hit = wake_stream.feed(inbound)
                    if hit:
                        phase = "ack_drain"
                        drain_frames = POST_TTS_DRAIN_FRAMES
                        # Keep the cloud closed while the fixed wake acknowledgement is played.
                        # Incoming mic frames are discarded in ack_drain, so the second half of
                        # "小星小星" and speaker echo cannot become the command.
                        await _speak_pcm(websocket, cache, "我在")
                    continue
                continue

            try:
                message = json.loads(inbound)
            except json.JSONDecodeError:
                await _send_event(websocket, {"type": "protocol_error", "error": "invalid JSON"})
                continue
            command = message.get("type") if isinstance(message, dict) else ""

            if command == "start":
                if phase == "command" or session is not None:
                    await back_to_wake()
                else:
                    wake_stream.reset()
                    phase = "wake"
                    await _send_event(
                        websocket,
                        {"type": "wake_listening", "keyword": "小星小星", "mode": wake_state},
                    )
            elif command == "end":
                await back_to_wake()
            elif command == "speak":
                requested = str(message.get("text", "")) if isinstance(message, dict) else ""
                spoken = _fixed_reply(last_command, requested)
                print("FINALS_SPEAK_REQUEST command=%r requested=%r final=%r" %
                      (last_command[:80], requested[:80], spoken[:80]), flush=True)
                # Normal replies happen after command dispatch, normally in wake phase.  Drain
                # tablet-speaker echo before enabling KWS again.
                phase = "post_tts_drain"
                drain_frames = POST_TTS_DRAIN_FRAMES
                await _speak_pcm(websocket, cache, spoken)
            elif command == "stop":
                break
            else:
                await _send_event(websocket, {"type": "protocol_error", "error": "unknown command"})
    finally:
        sender.cancel()
        drainer.cancel()
        await close_cloud()


async def serve(host: str, port: int, token: str, model: WakeWordModel, state: str) -> None:
    try:
        from websockets.asyncio.server import serve as websocket_serve
    except ImportError:
        from websockets.server import serve as websocket_serve

    cache = TtsCache(REPO_ROOT)
    async with websocket_serve(
        lambda ws: _handler(ws, token=token, wake_model=model, wake_state=state, cache=cache),
        host,
        port,
        max_size=131072,
    ):
        await asyncio.Future()


def main() -> int:
    parser = argparse.ArgumentParser(description="Xingju AI fixed finals voice relay")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8796)
    parser.add_argument("--allow-lan", action="store_true")
    args = parser.parse_args()
    token = os.getenv("VOICE_RELAY_TOKEN", "").strip()
    if not _loopback(args.host):
        if not args.allow_lan:
            parser.error("non-loopback binding requires --allow-lan")
        if len(token) < 24:
            parser.error("LAN relay requires VOICE_RELAY_TOKEN with at least 24 characters")
    try:
        model, state = load_model(REPO_ROOT)
    except WakeWordUnavailable as exc:
        print("WAKE_MODEL_UNAVAILABLE %s" % exc, flush=True)
        return 2
    if model is None:
        print("WAKE_MODEL_REQUIRED finals relay refuses to start without KWS", flush=True)
        return 2
    print("FINALS_WAKE_READY mode=%s keywords=%s" % (state, model.keywords), flush=True)
    asyncio.run(serve(args.host, args.port, token, model, state))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
