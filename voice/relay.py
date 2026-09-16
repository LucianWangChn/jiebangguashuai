"""Authenticated tablet-to-relay WebSocket for the 「小星」 voice loop.

Design intent
-------------
A small local model listens for 「小星」. Only a hit opens the Huawei SIS cloud ASR
session, so ordinary room noise never reaches the cloud. After the command is
recognized the tablet drives the Product Agent (authorization included) and asks
this relay to speak the reply back with SIS RTTS.

The relay keeps every cloud credential on the computer: the tablet sends 16 kHz
mono PCM and receives text events plus synthesized PCM, never an AK/SK.

Wake gating is controlled by ``VOICE_WAKE_MODE``:

* ``auto`` (default) - require the wake word when a model is available, otherwise
  fall back to opening the cloud session on ``start`` exactly as before. The
  fallback is reported in the ``wake_listening`` event so it is never silent.
* ``required`` - refuse to serve without a working model.
* ``off`` - never listen for a wake word.

Protocol
--------
Client -> relay:
  ``{"type":"start"}``           begin a listening phase
  ``{"type":"end"}``             close the current command
  ``{"type":"speak","text":...}`` synthesize a reply and stream it back
  ``{"type":"stop"}``            end the session
  binary frames                 16 kHz mono S16LE PCM (40 ms per frame on the tablet)

Relay -> client:
  ``{"type":"wake_listening","keyword":"...","mode":"..."}``
  ``{"type":"wake","keyword":"..."}``
  ``cloud_connected`` / ``asr_started`` / ``asr_result{text,final}`` / ``asr_ended``
  / ``cloud_closed`` / ``asr_error`` / ``protocol_error``
  ``{"type":"audio_begin","sample_rate":16000,"channels":1,"format":"pcm16le"}``
  binary frames                synthesized PCM
  ``{"type":"audio_end"}``
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from voice.sis import SisAsrSession, SisSettings, synthesize_realtime_pcm
from voice.wake import WakeWordModel, WakeWordUnavailable, load_model

# 40 ms frames at 16 kHz mono: 400 frames is 16 s of audio, far more than the
# longest bounded command window, so a healthy session never fills the queue.
MAX_PENDING_FRAMES: int = 400
FLUSH_TIMEOUT_SECONDS: float = 10.0
TTS_CHUNK_BYTES: int = 3200  # 100 ms at 16 kHz mono 16-bit
REPO_ROOT = Path(__file__).resolve().parents[1]


def _loopback(host: str) -> bool:
    return host in {"127.0.0.1", "::1", "localhost"}


class TtsCache:
    """Cache synthesized replies under the Git-ignored .local area.

    The demo repeats a handful of fixed sentences ("好的，灯已打开。"), so caching
    removes a round trip and a cloud call from the critical path.
    """

    def __init__(self, root: Path) -> None:
        self._dir = root / ".local" / "tts-cache"
        self._dir.mkdir(parents=True, exist_ok=True)

    def _path(self, text: str) -> Path:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]
        return self._dir / ("%s.pcm" % digest)

    def get(self, text: str) -> bytes | None:
        path = self._path(text)
        if path.is_file() and path.stat().st_size > 0:
            return path.read_bytes()
        return None

    def put(self, text: str, pcm: bytes) -> None:
        if not pcm:
            return
        # Write then replace so a crashed synthesis never leaves a partial file.
        path = self._path(text)
        temporary = path.with_suffix(".part")
        temporary.write_bytes(pcm)
        temporary.replace(path)


async def _send_event(websocket: Any, event: dict[str, Any]) -> None:
    await websocket.send(json.dumps(event, ensure_ascii=False, separators=(",", ":")))


async def _speak(websocket: Any, cache: TtsCache, text: str) -> None:
    """Synthesize one reply and stream it as PCM frames the tablet can render."""
    phrase = text.strip()
    if not phrase:
        await _send_event(websocket, {"type": "protocol_error", "error": "speak text required"})
        return
    pcm = cache.get(phrase)
    if pcm is None:
        try:
            pcm = await asyncio.to_thread(synthesize_realtime_pcm, phrase)
        except Exception as exc:
            print("SPEAK_FAILED text=%r error=%s" % (phrase, type(exc).__name__), flush=True)
            await _send_event(websocket, {"type": "asr_error", "error": "tts " + type(exc).__name__})
            return
        cache.put(phrase, pcm)
    print("SPEAK text=%r pcm_bytes=%d seconds=%.2f cached=%s"
          % (phrase, len(pcm), len(pcm) / 32000.0, "hit" if cache.get(phrase) is not None else "miss"),
          flush=True)
    await _send_event(websocket, {
        "type": "audio_begin",
        "sample_rate": 16000,
        "channels": 1,
        "format": "pcm16le",
        "bytes": len(pcm),
    })
    for offset in range(0, len(pcm), TTS_CHUNK_BYTES):
        await websocket.send(pcm[offset:offset + TTS_CHUNK_BYTES])
    await _send_event(websocket, {"type": "audio_end"})


async def _handler(
    websocket: Any,
    *,
    token: str,
    wake_model: WakeWordModel | None,
    wake_state: str,
    tts_cache: TtsCache,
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
    session: SisAsrSession | None = None
    wake_stream = wake_model.open_stream() if wake_model is not None else None
    # The cloud session can die on its own (for example SIS.0304 "wait voice
    # timeout" when nobody speaks after the wake word). That must not strand the
    # tablet: the relay drops the dead session and returns to the wake phase.
    cloud_dead = {"value": False}
    # The cloud send path blocks (the vendor SDK sleeps after every audio slice),
    # so the receive loop must never wait on it: if it does, websockets stops
    # reading the socket, the tablet's send queue fills up and the tablet drops
    # PCM frames without any error.
    pending: asyncio.Queue = asyncio.Queue(maxsize=MAX_PENDING_FRAMES)

    def emit(event: dict[str, Any]) -> None:
        # Only a real cloud failure marks the session dead. asr_ended / cloud_closed
        # also fire on a normal close (the relay's own close_cloud), and treating
        # those as death made the *next* wake tear down its freshly opened session.
        if event.get("type") == "asr_error":
            cloud_dead["value"] = True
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
        deadline = loop.time() + FLUSH_TIMEOUT_SECONDS
        while not pending.empty() and loop.time() < deadline:
            await asyncio.sleep(0.02)

    async def open_cloud() -> bool:
        """Open the cloud session, reporting a failure as an event instead of dying."""
        nonlocal session
        candidate = SisAsrSession(SisSettings.from_environment(), emit)
        try:
            await asyncio.to_thread(candidate.open)
        except Exception as exc:
            # A missing SDK, credential or subscription must reach the tablet as a
            # readable error: dropping the socket would only show up as a mystery
            # "connection closed" on the device.
            await _send_event(websocket, {"type": "asr_error", "error": type(exc).__name__})
            return False
        session = candidate
        # A fresh session is healthy by definition; clearing the flag here is what
        # lets the second and later wake words work.
        cloud_dead["value"] = False
        return True

    async def close_cloud() -> None:
        nonlocal session
        if session is None:
            return
        await flush()
        closing, session = session, None
        cloud_dead["value"] = False
        try:
            await asyncio.to_thread(closing.finish)
        except Exception:
            # A session that the cloud already tore down cannot be finished again.
            pass

    async def recover_cloud() -> None:
        """Drop a dead cloud session and resume listening for the wake word."""
        nonlocal session
        if session is None or not cloud_dead["value"]:
            return
        closing, session = session, None
        cloud_dead["value"] = False
        # Frames queued for the dead session are worthless; drop them before the
        # drain task tries to push them and raises.
        while not pending.empty():
            try:
                pending.get_nowait()
            except asyncio.QueueEmpty:
                break
        try:
            await asyncio.to_thread(closing.finish)
        except Exception:
            pass
        if wake_stream is not None:
            wake_stream.reset()
            print("CLOUD_RECOVERED back_to_wake_phase", flush=True)
            await _send_event(websocket, {
                "type": "wake_listening",
                "keyword": wake_model.keywords if wake_model is not None else "",
                "mode": wake_state,
                "recovered": True,
            })

    sender = asyncio.create_task(send_events())
    drainer = asyncio.create_task(drain())
    try:
        async for inbound in websocket:
            # A cloud session that died on its own must be replaced by the wake
            # phase before this frame is interpreted.
            await recover_cloud()
            if isinstance(inbound, bytes):
                if session is not None:
                    await pending.put((session, inbound))
                    continue
                if wake_stream is not None:
                    # Keep the keyword spotter on the event loop: it is cheap for
                    # 40 ms frames and sherpa streams are not thread safe.
                    hit = wake_stream.feed(inbound)
                    if hit and await open_cloud():
                        await _send_event(websocket, {"type": "wake", "keyword": hit})
                    continue
                await _send_event(websocket, {"type": "protocol_error", "error": "start required"})
                continue

            try:
                message = json.loads(inbound)
            except json.JSONDecodeError:
                await _send_event(websocket, {"type": "protocol_error", "error": "invalid JSON"})
                continue
            command = message.get("type") if isinstance(message, dict) else ""

            if command == "start":
                if session is not None:
                    await _send_event(websocket, {"type": "protocol_error", "error": "already started"})
                    continue
                if wake_stream is not None:
                    wake_stream.reset()
                    await _send_event(websocket, {
                        "type": "wake_listening",
                        "keyword": wake_model.keywords if wake_model is not None else "",
                        "mode": wake_state,
                    })
                else:
                    await open_cloud()
            elif command == "end":
                await close_cloud()
                if wake_stream is not None:
                    wake_stream.reset()
            elif command == "speak":
                text = str(message.get("text", "")) if isinstance(message, dict) else ""
                print("SPEAK_REQUEST text=%r" % text[:60], flush=True)
                await _speak(websocket, tts_cache, text)
            elif command == "stop":
                break
            else:
                await _send_event(websocket, {"type": "protocol_error", "error": "unknown command"})
    finally:
        sender.cancel()
        drainer.cancel()
        await close_cloud()


async def serve(host: str, port: int, token: str, wake_model: WakeWordModel | None,
                wake_state: str, tts_cache: TtsCache) -> None:
    try:
        from websockets.asyncio.server import serve as websocket_serve
    except ImportError:  # pragma: no cover - depends on local setup
        from websockets.server import serve as websocket_serve

    async with websocket_serve(
        lambda ws: _handler(ws, token=token, wake_model=wake_model,
                            wake_state=wake_state, tts_cache=tts_cache),
        host,
        port,
        max_size=131072,
    ):
        await asyncio.Future()


def main() -> int:
    parser = argparse.ArgumentParser(description="relay 16 kHz PCM between the tablet and Huawei SIS")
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
    if model is not None:
        print("WAKE_READY mode=%s keywords=%s" % (state, model.keywords), flush=True)
    else:
        print("WAKE_DISABLED %s" % state, flush=True)

    asyncio.run(serve(args.host, args.port, token, model, state, TtsCache(REPO_ROOT)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
