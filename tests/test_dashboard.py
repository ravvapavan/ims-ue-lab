import os
import unittest
from unittest.mock import patch

from aiohttp import encode_basic_auth, web, WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer
from dashboard import access_policy


class AccessTests(unittest.IsolatedAsyncioTestCase):
    async def start(self, auth=True, edge=False):
        with patch.dict(
            os.environ,
            {
                "DASHBOARD_AUTH": str(auth).lower(),
                "DASHBOARD_EDGE_TLS": str(edge).lower(),
                "DASHBOARD_USERNAME": "tester",
                "DASHBOARD_PASSWORD": "unit-test-only",
            },
        ):
            app = web.Application(middlewares=[access_policy()])

        async def page(r):
            return web.Response(text="ok")

        async def media(r):
            ws = web.WebSocketResponse()
            await ws.prepare(r)
            await ws.send_str("ready")
            await ws.close()
            return ws

        app.router.add_get("/media/10002", media)
        app.router.add_route("*", "/{path:.*}", page)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.origin = str(self.client.make_url("/")).rstrip("/")
        self.auth = encode_basic_auth("tester", "unit-test-only")

    async def test_all_dashboard_paths(self):
        await self.start()
        for path in (
            "/",
            "/settings",
            "/live.js",
            "/api/10001/status",
            "/api/10002/frame",
            "/api/10001/script",
        ):
            r = await self.client.get(path)
            self.assertEqual(r.status, 401)
            self.assertIn("Basic", r.headers["WWW-Authenticate"])
            self.assertEqual(
                (
                    await self.client.get(path, headers={"Authorization": self.auth})
                ).status,
                200,
            )
        self.assertEqual(
            (
                await self.client.post(
                    "/api/10002/call",
                    headers={"Authorization": encode_basic_auth("tester", "incorrect")},
                )
            ).status,
            401,
        )
        self.assertEqual(
            (
                await self.client.post(
                    "/settings",
                    headers={
                        "Authorization": self.auth,
                        "Origin": "https://other.invalid",
                    },
                )
            ).status,
            403,
        )

    async def test_edge_websocket(self):
        await self.start(edge=True)
        secure = self.origin.replace("http:", "https:")
        for origin, auth, status in (
            (secure, None, 401),
            ("https://other.invalid", self.auth, 403),
            (None, self.auth, 403),
        ):
            with self.assertRaises(WSServerHandshakeError) as result:
                await self.client.ws_connect(
                    "/media/10002",
                    origin=origin,
                    headers={"Authorization": auth} if auth else {},
                )
            self.assertEqual(result.exception.status, status)
        ws = await self.client.ws_connect(
            "/media/10002", origin=secure, headers={"Authorization": self.auth}
        )
        self.assertEqual(await ws.receive_str(), "ready")

    async def test_plain_without_secret(self):
        await self.start(auth=False)
        self.assertEqual((await self.client.get("/")).status, 200)
        ws = await self.client.ws_connect("/media/10002", origin=self.origin)
        self.assertEqual(await ws.receive_str(), "ready")
        with self.assertRaises(WSServerHandshakeError):
            await self.client.ws_connect(
                "/media/10002",
                origin=self.origin.replace("http:", "https:"),
                headers={"X-Forwarded-Proto": "https"},
            )

    def test_empty_secret(self):
        with patch.dict(
            os.environ,
            {
                "DASHBOARD_AUTH": "true",
                "DASHBOARD_USERNAME": "demo",
                "DASHBOARD_PASSWORD": "",
            },
        ):
            with self.assertRaises(ValueError):
                access_policy()
