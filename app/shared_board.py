"""Conference sketch protocol over the two reliable, ordered Sketch streams."""

import asyncio
from collections import deque
import json
import re
import secrets

from aiohttp import web


def stroke(data):
    if data == {"clear": True}:
        return {"clear": True}
    if not isinstance(data, dict):
        raise ValueError("Expected a stroke")
    points = data.get("pointList")
    color = data.get("color")
    width = data.get("width")
    if not (
        isinstance(points, list)
        and 1 <= len(points) <= 512
        and isinstance(color, str)
        and re.fullmatch("#[0-9a-fA-F]{6}", color)
        and isinstance(width, (int, float))
        and 0 < width <= 32
        and all(
            isinstance(p, dict)
            and all(
                isinstance(p.get(axis), (float, int)) and -10 <= p[axis] <= limit
                for axis, limit in (("x", 930), ("y", 490))
            )
            for p in points
        )
    ):
        raise ValueError("Invalid conference stroke")
    return dict(
        pointList=[dict(x=p["x"], y=p["y"]) for p in points], color=color, width=width
    )


def available(leg):
    return leg.dc and leg.dc.readyState == "open" and leg.application


def send(leg, room, op, item=None):
    leg.dc.send(json.dumps(dict(room=room, op=op, item=item)).encode())
    leg.sent += 1


class Canvas:
    def __init__(self, room):
        self.room = room
        self.items = deque(maxlen=2000)

    def apply(self, item):
        if "clear" in item:
            self.items.clear()
        else:
            self.items.append(item)


class Sharing:
    def __init__(self, bridge):
        self.bridge = bridge
        self.legs = list(getattr(bridge, "legs", (bridge.current, bridge.resumed)))
        self.joining = None
        self.canvas = Canvas(secrets.token_hex(12))
        self.ready = set()
        self.active = False
        self.task = asyncio.create_task(self.run())

    async def prepare(self, leg):
        # Release the SIP lock while waiting for ACKs and bootstrap downloads.
        for target in (1, 2):
            if leg.mode >= target:
                continue
            if target == 2:
                while leg.bdc != "Ready":
                    if leg.bdc == "Failed":
                        raise ValueError("Bootstrap failed")
                    await asyncio.sleep(0.1)
            # A guest may still be fetching its verified module after ours
            # finishes. Retry only the launch offer on that temporary refusal.
            for delay in (0, 0.3, 1, 2, 4):
                await asyncio.sleep(delay)
                async with leg.lock:
                    await leg.change(target)
                while leg.pending_change:
                    await asyncio.sleep(0.05)
                if leg.mode == target:
                    break
                if target != 2 or "(488)" not in leg.error:
                    raise ValueError(leg.error or "Data Channel offer declined")
            else:
                raise ValueError(leg.error)
        while not available(leg):
            if leg.error or leg.bdc == "Failed":
                raise ValueError(leg.error or "Whiteboard download failed")
            await asyncio.sleep(0.1)

    async def run(self):
        try:
            async with asyncio.timeout(50):
                for leg in self.legs:
                    await self.prepare(leg)
                for leg in self.legs:
                    send(leg, self.canvas.room, "start")
                while not self.ready.issuperset(self.legs):
                    await asyncio.sleep(0.05)
            self.active = True
            while all(available(leg) for leg in self.legs):
                await asyncio.sleep(0.3)
            raise ValueError("A whiteboard channel disconnected")
        except Exception as exc:
            self.bridge.board_error = str(exc) or "Whiteboard setup timed out"
            self.stop()

    def extend(self, leg):
        self.joining = asyncio.create_task(self.catch_up(leg))

    async def catch_up(self, leg):
        try:
            async with asyncio.timeout(50):
                await self.prepare(leg)
                send(leg, self.canvas.room, "start")
                while leg not in self.ready:
                    await asyncio.sleep(0.05)
                # Snapshot and subscribe in one event-loop turn so no writes
                # are lost between replay and normal ordered delivery.
                for item in self.canvas.items:
                    send(leg, self.canvas.room, "update", item)
                self.legs.append(leg)
        except Exception as exc:
            self.bridge.board_error = str(exc) or "New participant could not join board"
            self.stop()
        finally:
            self.joining = None

    def drop(self, leg):
        if not self.active or self.joining:
            self.stop()
        elif leg in self.legs:
            self.ready.discard(leg)
            self.legs.remove(leg)

    def stop(self):
        if self.joining and self.joining is not asyncio.current_task():
            self.joining.cancel()
        if self.task is not asyncio.current_task():
            self.task.cancel()
        for leg in getattr(self.bridge, "legs", self.legs):
            if leg.dc and leg.dc.readyState == "open":
                send(leg, self.canvas.room, "stop")
        self.bridge.sharing = None

    def publish(self, item):
        if not self.active or not all(available(d) for d in self.legs):
            raise ValueError("Board unavailable")
        self.canvas.apply(item)
        for leg in self.legs:
            send(leg, self.canvas.room, "update", item)


def receive(leg, message):
    room = message.get("room")
    if not isinstance(room, str) or not re.fullmatch("[0-9a-f]{24}", room):
        raise ValueError("Invalid board ID")
    op = message.get("op")
    bridge = leg.lines.bridge
    if bridge:
        share = bridge.sharing
        if share and room == share.canvas.room:
            if op == "ready":
                share.ready.add(leg)
            elif op == "draw":
                share.publish(stroke(message.get("item")))
    elif op == "start" and available(leg):
        leg.guest_board = Canvas(room)
        send(leg, room, "ready")
    elif leg.guest_board and leg.guest_board.room == room:
        if op == "stop":
            leg.guest_board = None
        elif op == "update":
            leg.guest_board.apply(stroke(message.get("item")))


def draw(leg, data):
    bridge = leg.lines.bridge
    share = bridge.sharing if bridge else None
    board = share.canvas if share else leg.guest_board
    if not board or data.get("room") != board.room or not available(leg):
        raise web.HTTPConflict(text="Shared board changed")
    try:
        item = stroke(data.get("item"))
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc))
    if share:
        if not share.active or not all(available(d) for d in share.legs):
            raise web.HTTPConflict(text="Board unavailable")
        share.publish(item)
    else:
        send(leg, board.room, "draw", item)
