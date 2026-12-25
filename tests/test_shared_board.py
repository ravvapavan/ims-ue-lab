"""Check the conference application protocol independently of SIP timing."""

import asyncio
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from aiohttp import web
from shared_board import Sharing, draw, receive, stroke


class Leg:
    def __init__(self, bridge=None):
        self.lines = SimpleNamespace(bridge=bridge)
        self.sent = 0
        self.dc = Mock(readyState="open")
        self.application = b"verified"
        self.guest_board = None
        self.mode = 2


class BoardTests(unittest.IsolatedAsyncioTestCase):
    def test_invalid_updates(self):
        valid = dict(pointList=[dict(x=0, y=0)], color="#334455", width=2)
        for invalid in [
            {},
            None,
            dict(valid, width=-1),
            dict(valid, color="bad"),
            dict(valid, pointList=[None]),
            dict(valid, pointList=[dict(x=float("nan"), y=2)]),
            dict(valid, pointList=valid["pointList"] * 513),
        ]:
            with self.assertRaises(ValueError):
                stroke(invalid)

    def test_late_guest_packets_do_not_replace_current_drawing(self):
        guest = Leg()
        room = "a" * 24
        receive(guest, dict(room=room, op="start"))
        self.assertEqual(json.loads(guest.dc.send.call_args.args[0])["op"], "ready")
        current = guest.guest_board
        current.apply({"pointList": [{"x": 2, "y": 2}]})
        for op in ("update", "stop"):
            receive(guest, dict(room="b" * 24, op=op, item={"clear": True}))
        self.assertIs(current, guest.guest_board)
        self.assertEqual(len(current.items), 1)
        receive(guest, dict(room=room, op="stop"))
        with self.assertRaises(web.HTTPConflict):
            draw(guest, dict(room=room, item={"clear": True}))

    async def test_stop_and_reopen(self):
        bridge = SimpleNamespace()
        a, b = bridge.current, bridge.resumed = Leg(bridge), Leg(bridge)
        previous = None
        for _ in range(2):
            share = bridge.sharing = Sharing(bridge)
            room = share.canvas.room
            self.assertNotEqual(room, previous)
            previous = room
            await asyncio.sleep(0)
            for leg in (a, b):
                receive(leg, dict(room=room, op="ready"))
            await asyncio.sleep(0.1)
            self.assertTrue(share.active)
            self.assertFalse(share.canvas.items)
            receive(
                b,
                dict(
                    room=room,
                    op="draw",
                    item=dict(pointList=[dict(x=2, y=3)], color="#004488", width=2),
                ),
            )
            self.assertEqual(len(share.canvas.items), 1)
            self.assertEqual(a.dc.send.call_args, b.dc.send.call_args)
            share.stop()
            await asyncio.gather(share.task, return_exceptions=True)
            self.assertIsNone(bridge.sharing)
            self.assertEqual(json.loads(a.dc.send.call_args.args[0])["op"], "stop")

    async def test_channel_loss_stops_both_copies(self):
        bridge = SimpleNamespace()
        a, b = bridge.current, bridge.resumed = Leg(bridge), Leg(bridge)
        share = bridge.sharing = Sharing(bridge)
        share.ready.update((a, b))
        await asyncio.sleep(0)
        b.dc.readyState = "closed"
        await asyncio.wait_for(share.task, 1)
        self.assertIsNone(bridge.sharing)
        self.assertIn("disconnected", bridge.board_error)
        self.assertEqual(json.loads(a.dc.send.call_args.args[0])["op"], "stop")
