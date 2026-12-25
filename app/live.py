"""A call-scoped bridge between a localhost browser and the UE RTP workers."""

import asyncio
from collections import deque
import time
from aiohttp import web, WSMsgType, WSServerHandshakeError

FRAME_BYTES = 480 * 270 * 4
SILENCE = b"\xd5" * 160


class Live:
    def __init__(self):
        self.owner = None
        self.mic = deque(maxlen=5)
        self.playback = asyncio.Queue(5)
        self.listening = False
        self.rgba = None
        self.video_time = self.audio_time = 0

    def clear(self):
        self.mic.clear()
        self.rgba = None
        self.listening = False
        self.video_time = self.audio_time = 0
        while not self.playback.empty():
            self.playback.get_nowait()

    def status(self):
        now = time.monotonic()
        return {
            "camera": self.rgba is not None and now - self.video_time < 1,
            "microphone": self.audio_time > 0 and now - self.audio_time < 0.4,
            "speaker": self.listening,
        }

    def frame(self):
        return self.rgba if time.monotonic() - self.video_time < 1 else None

    def sample(self):
        return self.mic.popleft() if self.mic else SILENCE

    def receive_audio(self, data):
        if self.listening:
            if self.playback.full():
                self.playback.get_nowait()
            self.playback.put_nowait(data)

    async def send_audio(self, ws):
        while True:
            data = await self.playback.get()
            if self.listening:
                await ws.send_bytes(data)

    async def close(self):
        ws, self.owner = self.owner, None
        self.clear()
        if ws is not None:
            await ws.close()

    async def connect(self, r, video):
        if self.owner is not None:
            raise web.HTTPConflict(text="Media controls in use")
        ws = web.WebSocketResponse(max_msg_size=FRAME_BYTES + 1, heartbeat=10)
        self.owner = ws
        writer = None
        try:
            await ws.prepare(r)
            writer = asyncio.create_task(self.send_audio(ws))
            async for message in ws:
                data = message.data
                if message.type == WSMsgType.BINARY and len(data) == 160:
                    self.mic.append(data)
                    self.audio_time = time.monotonic()
                elif message.type == WSMsgType.BINARY and len(data) == FRAME_BYTES:
                    if not video():
                        continue  # Late camera frame after downgrade.
                    self.rgba = data
                    self.video_time = time.monotonic()
                elif message.type == WSMsgType.TEXT and data in ("listen", "quiet"):
                    self.listening = data == "listen"
                elif data == "pattern":
                    self.rgba = None
                elif data == "mute":
                    self.mic.clear()
                    self.audio_time = 0
                else:
                    await ws.close(code=1003)
                    break
        finally:
            if writer:
                writer.cancel()
                await asyncio.gather(writer, return_exceptions=True)
            if self.owner is ws:
                self.owner = None
                self.clear()
        return ws


async def relay(src, dst):
    async for msg in src:
        if msg.type == WSMsgType.BINARY:
            await dst.send_bytes(msg.data)
        elif msg.type == WSMsgType.TEXT:
            await dst.send_str(msg.data)
        else:
            break


async def proxy(r, url):
    try:
        peer = await r.app["client"].ws_connect(
            url, origin=url.split("/media/")[0].replace("ws://", "http://")
        )
    except WSServerHandshakeError as exc:
        if exc.status == 409:
            raise web.HTTPConflict(text="Media session changed")
        raise web.HTTPBadGateway() from exc
    async with peer:
        ws = web.WebSocketResponse(max_msg_size=FRAME_BYTES + 1, heartbeat=10)
        await ws.prepare(r)
        tasks = [
            asyncio.create_task(relay(ws, peer)),
            asyncio.create_task(relay(peer, ws)),
        ]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await ws.close()
        return ws
