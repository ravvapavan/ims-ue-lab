"""One independent, ephemeral dashboard presentation per conference."""

import asyncio
import secrets
from urllib.parse import urlencode

from aiohttp import web, WSMsgType

import live

MAX_FRAME = 480 * 1024


class Presentation:
    def __init__(self, member):
        self.member = member
        self.id = secrets.token_hex(12)
        self.source = web.WebSocketResponse(max_msg_size=MAX_FRAME, heartbeat=10)
        self.viewers = {}
        self.latest = None
        self.frames = 0

    def status(self):
        return dict(id=self.id, member=self.member, frames=self.frames)

    def publish(self, frame):
        # Each slow browser skips ahead instead of accumulating frames.
        self.latest = frame
        for queue in self.viewers:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(frame)

    def remove(self, bridge, member):
        if self.member == member:
            self.stop(bridge)
            return
        for queue, viewer in list(self.viewers.items()):
            if viewer == member:
                self.viewers.pop(queue)
                if queue.full():
                    queue.get_nowait()
                queue.put_nowait(None)

    def stop(self, bridge):
        if bridge.screen is self:
            bridge.screen = None
            self.publish(None)
            if self.source.prepared:
                asyncio.create_task(self.source.close())

    async def present(self, request, bridge):
        try:
            await self.source.prepare(request)
            if bridge.screen is not self:
                return self.source
            await self.source.send_str(self.id)
            while bridge.screen is self:
                msg = await self.source.receive(timeout=15)
                if msg.type != WSMsgType.BINARY:
                    break
                data = msg.data
                if not data.startswith(b"\xff\xd8\xff") or not data.endswith(
                    b"\xff\xd9"
                ):
                    break
                self.frames += 1
                self.publish(data)
        except (asyncio.TimeoutError, ConnectionError):
            pass
        finally:
            self.stop(bridge)
        return self.source

    async def watch(self, request, member):
        ws = web.WebSocketResponse(heartbeat=10)
        queue = asyncio.Queue(maxsize=1)
        self.viewers[queue] = member
        if self.latest:
            queue.put_nowait(self.latest)

        async def pump():
            while not ws.closed:
                frame = await queue.get()
                if frame is None:
                    break
                await asyncio.wait_for(ws.send_bytes(frame), 5)

        tasks = []
        try:
            await ws.prepare(request)
            tasks = [asyncio.create_task(pump()), asyncio.create_task(ws.receive())]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.viewers.pop(queue, None)
            await ws.close()
        return ws


async def handle(request, lines, peer):
    query = request.query
    action = request.match_info["action"]
    cid, member, session = (
        query.get(k, "") for k in ("conference", "member", "session")
    )
    if not cid or not member or max(map(len, (cid, member, session))) > 256:
        raise web.HTTPBadRequest()
    if peer:
        params = urlencode(dict(conference=cid, member=member, session=session))
        return await live.proxy(request, f"ws://{peer}{request.path}?{params}")
    bridge = lines.bridge
    if not bridge or bridge.id != cid or member not in bridge.members:
        raise web.HTTPConflict(text="Conference changed")
    if action == "present":
        if bridge.screen:
            raise web.HTTPConflict(text="Screen already in use")
        bridge.screen = Presentation(member)
        return await bridge.screen.present(request, bridge)
    if not bridge.screen or session != bridge.screen.id:
        raise web.HTTPConflict(text="Presentation changed")
    return await bridge.screen.watch(request, member)
