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
from typing import Any

from voice.relay import REPO_ROOT, MAX_PENDING_FRAMES, TTS_CHUNK_BYTES, TtsCache, _loopback, _send_event
from voice.sis import SisAsrSession, SisSettings, synthesize_realtime_pcm

HOME_REPLY = (
    "欢迎回家。已按你的习惯准备：灯光自动、亮度65%、空调26度、窗帘打开。"
    "当前已接入的灯光模式已执行。"
)


def _fixed_reply(last_command: str, requested: str) -> str:
    text = last_command.replace(" ", "").replace("，", "").replace("。", "")
    if "空气质量传感器" in text and ("接" in text or "系统" in text):
        return "正在启动码道。"
    if "回家" in text:
        return HOME_REPLY
    if "开灯" in text or "把灯打开" in text:
        return "已开灯。"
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
                requested = str(message.get("text", "")) if isinstance(message, dict) else ""
                spoken = _fixed_reply(last_command, requested)
                print(
                    "FINALS_SPEAK_REQUEST command=%r requested=%r final=%r"
                    % (last_command[:80], requested[:80], spoken[:80]),
                    flush=True,
                )
                await _speak_pcm(websocket, cache, spoken)
            elif command == "stop":
                break
            else:
                await _send_event(websocket, {"type": "protocol_error", "error": "unknown command"})
    finally:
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

