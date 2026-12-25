"""Presentation isolation, origin policy, and cleanup without physical capture."""

import asyncio
import unittest
from types import SimpleNamespace

from aiohttp import web, WSMsgType, WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer
from dashboard import access_policy
from screen import Presentation, handle


class ScreenTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bridge = SimpleNamespace(
            id="one", members={"host": None, "guest": object()}, screen=None
        )
        lines = SimpleNamespace(bridge=self.bridge)

        async def handler(request):
            return await handle(request, lines, None)

        app = web.Application(middlewares=[access_policy()])
        app.router.add_get("/media/10001/{action:present|watch}", handler)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.origin = str(self.client.make_url("/")).rstrip("/")
        self.present = "/media/10001/present?conference=one&member=host"

    async def test_invalid_origin_and_payload(self):
        with self.assertRaises(WSServerHandshakeError) as exc:
            await self.client.ws_connect(
                self.present, origin="https://unrelated.invalid"
            )
        self.assertEqual(exc.exception.status, 403)
        ws = await self.client.ws_connect(self.present, origin=self.origin)
        await ws.receive_str()
        await ws.send_bytes(b"not a picture")
        self.assertIn(
            (await ws.receive(timeout=2)).type, (WSMsgType.CLOSE, WSMsgType.CLOSED)
        )
        self.assertIsNone(self.bridge.screen)

    async def test_removed_viewer_and_presenter(self):
        sender = await self.client.ws_connect(self.present, origin=self.origin)
        session = await sender.receive_str()
        viewer = await self.client.ws_connect(
            "/media/10001/watch?conference=one&member=guest&session=" + session,
            origin=self.origin,
        )
        self.bridge.screen.remove(self.bridge, "guest")
        self.assertEqual((await viewer.receive(timeout=2)).type, WSMsgType.CLOSE)
        self.assertEqual(self.bridge.screen.id, session)
        self.bridge.screen.remove(self.bridge, "host")
        self.assertEqual((await sender.receive(timeout=2)).type, WSMsgType.CLOSE)
        self.assertIsNone(self.bridge.screen)

    async def test_slow_viewer_and_old_session(self):
        screen = self.bridge.screen = Presentation("guest")
        queue = asyncio.Queue(1)
        screen.viewers[queue] = "host"
        for n in range(200):
            screen.publish(bytes([n]))
        self.assertEqual(queue.get_nowait(), bytes([199]))
        screen.stop(self.bridge)
        self.assertIsNone(screen.latest)
        self.assertIsNone(queue.get_nowait())
        replacement = self.bridge.screen = Presentation("host")
        screen.stop(self.bridge)
        self.assertIs(self.bridge.screen, replacement)
