"""Whiteboard bootstrap server for local UEs."""

import asyncio, json, os, re, socket
from aiohttp import web, ClientSession, ClientTimeout, DummyCookieJar
from bootstrap import Link, SCRIPT, MF
from lab import Wire, LabDTLS
import settings

sessions = {}


async def module():
    # The peer cannot supply a destination in a BDC request.
    host = os.getenv("SETTINGS_HOST", "127.0.0.1")
    port = int(os.getenv("UE_WEB_BASE", "8080"))
    async with ClientSession(
        timeout=ClientTimeout(total=5), cookie_jar=DummyCookieJar()
    ) as client:
        if settings.managed:
            # No dashboard credentials or TLS bypass needed for the mock MF.
            url = settings.defaults()["ims"].get("dc_url")
        else:
            async with client.get(
                f"http://{host}:{port}/settings", allow_redirects=False
            ) as res:
                res.raise_for_status()
                url = (await res.json())["ims"].get("dc_url")
        if not url:
            return "200 OK", SCRIPT
        async with client.get(
            url,
            allow_redirects=False,
            auto_decompress=False,
            headers={"Accept-Encoding": "identity"},
        ) as res:
            if res.status != 200:
                return f"502 DC server HTTP {res.status}", b""
            if res.headers.get("Content-Encoding", "identity") != "identity":
                return "415 Expected uncompressed JavaScript", b""
            data = bytearray()
            async for chunk in res.content.iter_chunked(8192):
                data.extend(chunk)
                if len(data) > 60 * 1024:
                    return "413 Whiteboard exceeds 60 KiB", b""
            if not data or data.lstrip().startswith(b"<"):
                return "415 Expected JavaScript module", b""
            return "200 OK", bytes(data)


async def serve(channel, raw, owner):
    key = channel.id, raw.split(b"\r\n")[0]
    if key == (0, b"GET /sample.js HTTP/1.1"):
        mime = "text/javascript"
        try:
            status, data = await module()
        except asyncio.TimeoutError:
            status, data = "504 DC server timeout", b""
        except Exception:
            status, data = "502 Check DC URL, DNS and TLS", b""
    elif key == (10, b"GET /profile HTTP/1.1"):
        status, mime, data = (
            "200 OK",
            "application/json",
            json.dumps({"owner": owner}).encode(),
        )
    else:
        status, mime, data = "404 Not Found", "text/plain", b""
    if channel.readyState == "open":
        channel.send(
            f"HTTP/1.1 {status}\r\nContent-Type: {mime}\r\nContent-Length: {len(data)}\r\n\r\n".encode()
            + data
        )


async def release(owner):
    if owner in sessions:
        _, link, task, pending = sessions.pop(owner)
        for request in pending:
            request.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await link.close()


async def handle(request):
    owner = request.match_info["owner"]
    if not 10001 <= int(owner) < 10001 + settings.count:
        raise web.HTTPNotFound()
    key = (owner, request.query.get("slot", "0"))
    if key[1] not in {str(i) for i in range(settings.capacity - 1)}:
        raise web.HTTPBadRequest()
    if request.method == "DELETE":
        if key in sessions and sessions[key][0] == request.query.get("call"):
            await release(key)
        return web.Response(status=204)
    data = await request.json()
    offer = data["sdp"]
    port = int(re.search(r"m=application (\d+)", offer)[1])
    if port < 1024:
        raise web.HTTPBadRequest()
    await release(key)
    wire = (
        await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: Wire("controlling"),
            local_addr=(socket.gethostbyname(MF), 0),
            remote_addr=(request.remote, port),
        )
    )[1]
    link = Link(wire, LabDTLS, True)
    pending = set()

    def route(c, d):
        if len(pending) < 2 and isinstance(d, bytes):
            request = asyncio.create_task(serve(c, d, owner))
            pending.add(request)
            request.add_done_callback(pending.discard)

    task = asyncio.create_task(asyncio.wait_for(link.connect(offer, route), 12))
    sessions[key] = (data["call"], link, task, pending)
    return web.json_response({"sdp": link.description()})


async def cleanup(app):
    for owner in list(sessions):
        await release(owner)


app = web.Application()
app.router.add_post("/session/{owner:100[0-9][0-9]}", handle)
app.router.add_delete("/session/{owner:100[0-9][0-9]}", handle)
app.on_cleanup.append(cleanup)
web.run_app(app, host=os.getenv("BIND", "127.0.0.1"), port=8110)
