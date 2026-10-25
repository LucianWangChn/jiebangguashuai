"""Finals-specific XiaoXing voice relay (post-wake ASR & TTS).

Tablet performs native on-device KWS for "小星小星". Once awakened, tablet connects/starts
this relay over LAN to perform Huawei SIS streaming ASR and receive TTS audio PCM.
No wake word detection runs on this computer relay.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import uuid
from typing import Any

from voice.relay import REPO_ROOT, MAX_PENDING_FRAMES, TTS_CHUNK_BYTES, TtsCache, _loopback, _send_event
from voice.sis import SisAsrSession, SisSettings, synthesize_realtime_pcm


async def _speak_pcm(
    websocket: Any,
    cache: TtsCache,
    text: str,
    playback_id: str,
    ready: asyncio.Event,
) -> None:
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
            "playback_id": playback_id,
            "sample_rate": 16000,
            "channels": 1,
            "format": "pcm16le",
            "bytes": len(pcm),
        },
    )
    try:
        await asyncio.wait_for(ready.wait(), timeout=5.0)
    except TimeoutError:
        print("FINALS_SPEAK_ABORT playback_id=%s reason=audio_ready_timeout" % playback_id, flush=True)
        return
    for offset in range(0, len(pcm), TTS_CHUNK_BYTES):
        await websocket.send(pcm[offset : offset + TTS_CHUNK_BYTES])
    await _send_event(websocket, {"type": "audio_end"})


async def _handler(
    websocket: Any,
    *,
    token: str,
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
    session: SisAsrSession | None = None
    last_command = ""
    playback_id = ""
    playback_ready: asyncio.Event | None = None
    speak_task: asyncio.Task | None = None

    def emit(event: dict[str, Any]) -> None:
        nonlocal last_command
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
        nonlocal session
        candidate = SisAsrSession(SisSettings.from_environment(), emit)
        try:
            await asyncio.to_thread(candidate.open)
        except Exception as exc:
            await _send_event(websocket, {"type": "asr_error", "error": type(exc).__name__})
            return False
        session = candidate
        await _send_event(websocket, {"type": "asr_started"})
        return True

    async def close_cloud() -> None:
        nonlocal session
        current = session
        session = None
        if current is None:
            return
        deadline = loop.time() + 5.0
        while not pending.empty() and loop.time() < deadline:
            await asyncio.sleep(0.02)
        try:
            await asyncio.to_thread(current.finish)
        except Exception:
            pass
        await _send_event(websocket, {"type": "asr_ended"})

    sender = asyncio.create_task(send_events())
    drainer = asyncio.create_task(drain_cloud_audio())
    try:
        async for inbound in websocket:
            if isinstance(inbound, bytes):
                if session is not None:
                    await pending.put((session, inbound))
                continue

            try:
                message = json.loads(inbound)
            except json.JSONDecodeError:
                await _send_event(websocket, {"type": "protocol_error", "error": "invalid JSON"})
                continue
            command = message.get("type") if isinstance(message, dict) else ""

            if command == "start":
                await close_cloud()
                while not pending.empty():
                    try:
                        pending.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                await open_cloud()
            elif command == "end":
                await close_cloud()
            elif command == "speak":
                if speak_task is not None and not speak_task.done():
                    await _send_event(websocket, {"type": "protocol_error", "error": "speech already active"})
                    continue
                requested = str(message.get("text", "")) if isinstance(message, dict) else ""
                # The tablet has already selected the user-visible completion
                # text.  Never substitute a canned phrase here: doing so made
                # the chat say one result while TTS announced another.
                spoken = requested.strip()
                print(
                    "FINALS_SPEAK_REQUEST command=%r requested=%r final=%r"
                    % (last_command[:80], requested[:80], spoken[:80]),
                    flush=True,
                )
                playback_id = uuid.uuid4().hex
                playback_ready = asyncio.Event()
                speak_task = asyncio.create_task(
                    _speak_pcm(websocket, cache, spoken, playback_id, playback_ready)
                )
            elif command == "audio_ready":
                received_id = str(message.get("playback_id", "")) if isinstance(message, dict) else ""
                if playback_ready is not None and received_id == playback_id:
                    playback_ready.set()
                else:
                    await _send_event(websocket, {"type": "protocol_error", "error": "unknown playback id"})
            elif command == "stop":
                break
            else:
                await _send_event(websocket, {"type": "protocol_error", "error": "unknown command"})
    finally:
        if speak_task is not None:
            speak_task.cancel()
        sender.cancel()
        drainer.cancel()
        await close_cloud()


async def serve(host: str, port: int, token: str) -> None:
    try:
        from websockets.asyncio.server import serve as websocket_serve
    except ImportError:
        from websockets.server import serve as websocket_serve

    cache = TtsCache(REPO_ROOT)
    async with websocket_serve(
        lambda ws: _handler(ws, token=token, cache=cache),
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
    print("FINALS_RELAY_READY host=%s port=%d allow_lan=%s" % (args.host, args.port, args.allow_lan), flush=True)
    asyncio.run(serve(args.host, args.port, token))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
