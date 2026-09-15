"""Authenticated tablet-to-SIS PCM WebSocket relay.

The relay keeps the Huawei AK/SK on the computer.  The tablet sends only
16 kHz, 16-bit, mono PCM after local wake-word detection; it never receives
long-lived cloud credentials.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from typing import Any

from voice.sis import SisAsrSession, SisSettings

# 40 ms frames at 16 kHz mono: 400 frames is 16 s of audio, far more than the
# longest bounded command window, so a healthy session never fills the queue.
MAX_PENDING_FRAMES: int = 400
FLUSH_TIMEOUT_SECONDS: float = 10.0


def _loopback(host: str) -> bool:
    return host in {"127.0.0.1", "::1", "localhost"}


async def _handler(websocket: Any, *, token: str) -> None:
    headers = getattr(websocket, "request_headers", None)
    if headers is None:
        request = getattr(websocket, "request", None)
        headers = getattr(request, "headers", {})
    if token and headers.get("Authorization", "") != "Bearer " + token:
        await websocket.close(4401, "unauthorized")
        return
    loop = asyncio.get_running_loop()
    events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    session: SisAsrSession | None = None
    # The cloud send path blocks (the vendor SDK sleeps after every audio slice),
    # so the receive loop must never wait on it: if it does, websockets stops
    # reading the socket, the tablet's send queue fills up and the tablet drops
    # PCM frames without any error. A single drain task keeps that work off the
    # receive path; the queue holds at most MAX_PENDING_FRAMES of audio.
    pending: asyncio.Queue = asyncio.Queue(maxsize=MAX_PENDING_FRAMES)

    def emit(event: dict[str, Any]) -> None:
        loop.call_soon_threadsafe(events.put_nowait, event)

    async def send_events() -> None:
        while True:
            event = await events.get()
            await websocket.send(json.dumps(event, ensure_ascii=False, separators=(",", ":")))

    async def drain() -> None:
        while True:
            target, payload = await pending.get()
            try:
                await asyncio.to_thread(target.send_pcm16le, payload)
            except Exception:
                # A dead session must not stop the drain for the rest of the run.
                continue

    async def flush() -> None:
        # Let the drain catch up so the tail of the utterance reaches SIS before END.
        deadline = loop.time() + FLUSH_TIMEOUT_SECONDS
        while not pending.empty() and loop.time() < deadline:
            await asyncio.sleep(0.02)

    sender = asyncio.create_task(send_events())
    drainer = asyncio.create_task(drain())
    try:
        async for inbound in websocket:
            if isinstance(inbound, bytes):
                if session is None:
                    await websocket.send('{"type":"protocol_error","error":"start required"}')
                else:
                    await pending.put((session, inbound))
                continue
            try:
                message = json.loads(inbound)
            except json.JSONDecodeError:
                await websocket.send('{"type":"protocol_error","error":"invalid JSON"}')
                continue
            command = message.get("type") if isinstance(message, dict) else ""
            if command == "start" and session is None:
                session = SisAsrSession(SisSettings.from_environment(), emit)
                await asyncio.to_thread(session.open)
            elif command == "end" and session is not None:
                await flush()
                await asyncio.to_thread(session.finish)
                session = None
            else:
                await websocket.send('{"type":"protocol_error","error":"invalid session transition"}')
    finally:
        sender.cancel()
        drainer.cancel()
        if session is not None:
            await asyncio.to_thread(session.finish)


async def serve(host: str, port: int, token: str) -> None:
    try:
        from websockets.asyncio.server import serve as websocket_serve
    except ImportError:  # pragma: no cover - depends on local setup
        from websockets.server import serve as websocket_serve
    async with websocket_serve(lambda ws: _handler(ws, token=token), host, port, max_size=131072):
        await asyncio.Future()


def main() -> int:
    parser = argparse.ArgumentParser(description="relay 16 kHz PCM from tablet to Huawei SIS")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8795)
    parser.add_argument("--allow-lan", action="store_true")
    args = parser.parse_args()
    token = os.getenv("VOICE_RELAY_TOKEN", "").strip()
    if not _loopback(args.host):
        if not args.allow_lan:
            parser.error("non-loopback binding requires --allow-lan")
        if len(token) < 24:
            parser.error("LAN relay requires VOICE_RELAY_TOKEN with at least 24 characters")
    asyncio.run(serve(args.host, args.port, token))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
