"""Run against an idle four-UE fixture. Exercises real WebSockets and PCMA RTP."""

import asyncio
import os
import socket
from collections import deque
from contextlib import AsyncExitStack
from aiohttp import ClientSession, WSMsgType

base = "http://127.0.0.1:" + os.getenv("LAB_PORT", "8080")
HOST, FIRST, SECOND = 3, 1, 4
users = (HOST, FIRST, SECOND)
# Orthogonal square waves aligned to each 160-sample RTP frame.
patterns = {
    n: [1 if i & (1 << k) else -1 for i in range(160)] for k, n in enumerate(users)
}
frames = {
    n: bytes(0x95 if sign == 1 else 0x15 for sign in signs)
    for n, signs in patterns.items()
}


def sources(frame):
    # Independent measurement: correlate each pattern with decoded signed amplitudes.
    def amplitude(code):
        x = code ^ 85
        e = (x >> 4) & 7
        return (1 if x & 128 else -1) * (
            (8 + 16 * (x & 15) + (256 if e else 0)) << max(0, e - 1)
        )

    pcm = list(map(amplitude, frame))
    return {
        n
        for n, wave in patterns.items()
        if abs(sum(x * y for x, y in zip(wave, pcm))) > 160 * 200
    }


async def main():
    async with ClientSession() as client:

        async def api(n, cmd="status", expected=200, **data):
            url = f"{base}/api/1000{n}/{cmd}"
            async with (
                client.get(url) if cmd == "status" else client.post(url, json=data)
            ) as r:
                assert r.status == expected, (cmd, r.status, await r.text())
                if expected == 200:
                    return await r.json()

        async def wait(n, **fields):
            for _ in range(160):
                s = await api(n)
                if all(s[k] == v for k, v in fields.items()):
                    return s
                await asyncio.sleep(0.05)
            raise AssertionError(
                (n, fields, s["state"], s["other_call"], s["dc_error"])
            )

        async def merge():
            await api(HOST, "merge")
            s = await wait(HOST, conference_pending=None)
            assert s["conference"], s["dc_error"]
            return s["conference"]["id"]

        for n in users:
            await wait(n, state="Idle")
        await api(HOST, "merge", expected=409)
        await api(HOST, "call", destination="10001", mode="whiteboard")
        await wait(FIRST, state="Incoming")
        await api(FIRST, "answer")
        first = await wait(HOST, state="Connected", dc="open", bdc="Ready")
        private = dict(pointList=[dict(x=21, y=44)], width=6, color="#111111")
        await api(HOST, "draw", **private)
        await wait(FIRST, board=[private])
        await api(HOST, "second", destination="10004", mode="video")
        await wait(SECOND, state="Incoming")
        await api(SECOND, "answer")
        video_call = await wait(HOST, state="Connected", party="10004")
        assert video_call["video"] and not video_call["can_merge"]
        await api(HOST, "merge", expected=409)
        await api(HOST, "downgrade")
        second = await wait(HOST, can_merge=True)
        await wait(SECOND, video=None, dc_pending=False)
        cid = await merge()
        await wait(FIRST, remote_held=False, dc="open")
        await api(HOST, "swap", expected=409)
        await api(HOST, "remove", expected=400, conference_id=cid, member="missing")
        await api(HOST, "remove", expected=409, conference_id=cid, member="host")
        await api(
            HOST, "remove", expected=409, member=first["call_id"], conference_id="stale"
        )
        await api(2, "call", destination="10003", mode="audio")
        await wait(2, state="Idle")
        received = {n: deque(maxlen=24) for n in users}

        arrivals = {n: deque(maxlen=1200) for n in users}

        async def feed(n, ws):
            while True:
                await ws.send_bytes(frames[n])
                await asyncio.sleep(0.02)

        async def listen(n, ws):
            async for msg in ws:
                if msg.type == WSMsgType.BINARY:
                    assert len(msg.data) == 160
                    received[n].append(sources(msg.data))
                    arrivals[n].append(asyncio.get_running_loop().time())

        async def check(muted=None):
            await asyncio.sleep(0.35)
            for q in received.values():
                q.clear()
            await asyncio.sleep(0.55)
            for n in users:
                wanted = set(users) - {n, muted}
                assert sum(v == wanted for v in received[n]) >= 8, (
                    n,
                    wanted,
                    received[n],
                )
                assert all(v <= wanted for v in received[n]), (n, wanted, received[n])

        tasks = []
        async with AsyncExitStack() as stack:
            try:
                for n in users:
                    s = await wait(n, state="Connected")
                    ws = await stack.enter_async_context(
                        client.ws_connect(
                            f"{base}/media/1000{n}?call=" + s["call_id"], origin=base
                        )
                    )
                    await ws.send_str("listen")
                    tasks.extend(
                        [
                            asyncio.create_task(feed(n, ws)),
                            asyncio.create_task(listen(n, ws)),
                        ]
                    )
                await check()
                await api(HOST, "share", conference_id=cid)
                shared = await wait(HOST, conference_pending=None)
                assert shared["conference"]["whiteboard"] == "open", shared[
                    "conference"
                ]
                room = shared["shared_board"]["room"]

                async def verify(items):
                    for n in users:
                        s = await wait(
                            n, shared_board={"room": room, "items": items}, dc="open"
                        )
                        assert s["board"] == ([private] if n == FIRST else [])

                await verify([])
                await api(FIRST, "draw", room="stale", item=private, expected=409)
                await api(HOST, "draw", room=room, item={"bad": True}, expected=400)
                updates = [dict(private, pointList=[dict(x=n, y=90)]) for n in users]
                await asyncio.gather(
                    *(api(n, "draw", room=room, item=d) for n, d in zip(users, updates))
                )
                for _ in range(100):
                    ordered = (await api(HOST))["shared_board"]["items"]
                    if len(ordered) == 3:
                        break
                    await asyncio.sleep(0.05)
                assert len(ordered) == 3 and all(d in ordered for d in updates)
                await verify(ordered)
                await api(HOST, "upgrade", conference_id="stale", expected=409)
                await api(HOST, "downgrade", conference_id=cid, expected=409)
                if os.getenv("TEST_BLOCK_GUEST_VIDEO") == "1":
                    # Only inside the shared direct fixture. UE-D is the second
                    # re-INVITE, so UE-A must roll back its accepted offer.
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as blocker:
                        blocker.bind(("0.0.0.0", 5096))
                        await api(HOST, "upgrade", conference_id=cid)
                        failed = await wait(HOST, conference_pending=None)
                        conf = failed["conference"]
                        assert conf["id"] == cid and conf["kind"] == "audio"
                        assert (
                            not conf["partial"] and "488" in conf["media_error"]
                        ), conf
                        await wait(FIRST, video=None, dc="open", dc_pending=False)
                        await check()
                    print(
                        "PASS second guest declined video, first rolled back, audio and DC preserved"
                    )
                # Keep the same independent presentation open across both
                # re-INVITEs, while the mixed audio and board tests run.
                import av
                from aiohttp import WSServerHandshakeError
                from fractions import Fraction

                codec = av.CodecContext.create("mjpeg", "w")
                codec.width, codec.height = 32, 18
                codec.pix_fmt = "yuvj420p"
                codec.time_base = Fraction(1, 10)

                def jpeg(value):
                    frame = av.VideoFrame(32, 18, "yuvj420p")
                    for i, plane in enumerate(frame.planes):
                        plane.update(bytes([128 if i else value]) * plane.buffer_size)
                    return bytes(codec.encode(frame)[0])

                async def connect_screen(action, member, session="", conference=cid):
                    return await stack.enter_async_context(
                        client.ws_connect(
                            f"{base}/media/1000{HOST}/{action}",
                            origin=base,
                            params=dict(
                                conference=conference, member=member, session=session
                            ),
                        )
                    )

                async def refused(*args):
                    try:
                        await connect_screen(*args)
                    except WSServerHandshakeError as exc:
                        assert exc.status == 409, exc.status
                    else:
                        raise AssertionError("Stale or concurrent presenter accepted")

                await refused("present", "not-a-member")
                await refused("present", "host", "", "stale")
                source = await connect_screen("present", first["call_id"])
                session = await source.receive_str(timeout=5)
                await refused("present", "host")
                await refused("watch", "host", "stale")
                await api(
                    HOST,
                    "stopscreen",
                    expected=409,
                    conference_id=cid,
                    session="old",
                    member=first["call_id"],
                )
                initial = jpeg(30)
                await source.send_bytes(initial)
                viewers = [
                    await connect_screen("watch", m["id"], session)
                    for m in shared["conference"]["members"]
                ]
                for viewer in viewers:
                    assert await viewer.receive_bytes(timeout=5) == initial
                for cmd, kind in (("upgrade", "video"), ("downgrade", "audio")):
                    before = {n: await api(n) for n in users}
                    for q in arrivals.values():
                        while len(q) > 1:
                            q.popleft()
                    await api(HOST, cmd, conference_id=cid)
                    result = await wait(HOST, conference_pending=None)
                    conf = result["conference"]
                    assert (
                        conf["kind"] == kind
                        and conf["id"] == cid
                        and not conf["media_error"]
                    ), conf
                    assert conf["screen"]["id"] == session
                    frame = jpeg(210 if kind == "video" else 95)
                    await source.send_bytes(frame)
                    for viewer in viewers:
                        assert await viewer.receive_bytes(timeout=5) == frame
                    await check()
                    await verify(ordered)
                    await api(SECOND, "draw", room=room, item={"clear": True})
                    await verify([])
                    await api(FIRST, "draw", room=room, item=updates[0])
                    ordered = updates[:1]
                    await verify(ordered)
                    for n in users:
                        s = await api(n)
                        assert (
                            s["state"] == "Connected"
                            and not s["held"]
                            and not s["remote_held"]
                        )
                        for field in ("call_id", "rtp_ssrc", "dc", "dtls"):
                            assert s[field] == before[n][field], (n, field)
                        assert s["tx"] > before[n]["tx"] and s["rx"] > before[n]["rx"]
                        assert bool(s["video"]) == (kind == "video")
                        if s["video"]:
                            assert s["video"]["frames"] > 0, s["video"]
                        times = list(arrivals[n])
                        assert (
                            len(times) > 10
                            and max(b - a for a, b in zip(times, times[1:])) < 0.5
                        ), (n, times)
                    assert (await api(HOST))["conference"]["frames"] > before[HOST][
                        "conference"
                    ]["frames"]
                print(
                    "PASS conference upgrade and downgrade with ongoing mixed audio, RTP identities and DC"
                )
                await api(
                    HOST,
                    "stopscreen",
                    conference_id=cid,
                    member=first["call_id"],
                    session=session,
                )
                for ws in [source, *viewers]:
                    assert (await ws.receive(timeout=5)).type in (
                        WSMsgType.CLOSE,
                        WSMsgType.CLOSED,
                    )
                assert (await api(HOST))["conference"]["screen"] is None
                await check()
                print(
                    "PASS screen relay, competing presenter, stale IDs, stop and mixed audio continuity"
                )
                for n, member in [
                    (FIRST, first["call_id"]),
                    (HOST, "host"),
                    (SECOND, second["call_id"]),
                ]:
                    await api(
                        HOST, "mute", conference_id=cid, member=member, muted=True
                    )
                    await check(n)
                    await api(
                        HOST, "mute", conference_id=cid, member=member, muted=False
                    )
                await check()
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        await api(HOST, "split", conference_id=cid)
        await wait(HOST, can_merge=True, conference=None)
        await wait(FIRST, remote_held=True, shared_board=None, board=[private])
        await wait(SECOND, shared_board=None)
        await api(HOST, "draw", room=room, item=private, expected=409)
        print(
            "PASS shared drawing, order, clear, private isolation, video switches and split"
        )
        cid = await merge()
        await api(HOST, "share", conference_id=cid)
        reopened = await wait(HOST, conference_pending=None)
        assert reopened["conference"]["whiteboard"] == "open"
        previous = room
        room = reopened["shared_board"]["room"]
        assert previous != room
        await verify([])
        await api(SECOND, "draw", room=previous, item=private, expected=409)
        await api(HOST, "remove", member=second["call_id"], conference_id=cid)
        await wait(FIRST, shared_board=None, board=[private])
        await wait(SECOND, state="Idle")
        await wait(
            HOST, call_id=first["call_id"], conference=None, other_call=None, dc="open"
        )
        await api(HOST, "second", destination="10004", mode="audio")
        await wait(SECOND, state="Incoming")
        await api(SECOND, "answer")
        await wait(HOST, can_merge=True)
        await merge()
        await api(FIRST, "end")
        await wait(
            HOST, conference=None, other_call=None, state="Connected", party="10004"
        )
        await api(HOST, "end")
        for n in users:
            await wait(n, state="Idle")
        print(
            "PASS three-way PCMA mix-minus, guest and host mute, split, rejoin, removal and departure"
        )

        # Reuse the same SIP fixture, this time with two H.264 dialogs.
        import av

        await api(HOST, "call", destination="10001", mode="video")
        await wait(FIRST, state="Incoming")
        await api(FIRST, "answer")
        await wait(HOST, state="Connected")
        await api(HOST, "second", destination="10004", mode="video")
        await wait(SECOND, state="Incoming")
        await api(SECOND, "answer")
        initial = await wait(HOST, can_merge=True)
        cid = await merge()
        await wait(FIRST, remote_held=False)
        assert (await api(HOST))["conference"]["kind"] == "video"
        # R=host, G=first, B=second. Sample the actual decoded JPEG previews.
        expected = {HOST: (2, 1), FIRST: (0, 2), SECOND: (0, 1)}
        decoder = av.CodecContext.create("mjpeg", "r")

        async def colors(n):
            async with client.get(f"{base}/api/1000{n}/frame") as r:
                if r.status == 404:
                    return ()
                assert r.status == 200
                frame = decoder.decode(av.Packet(await r.read()))[0].reformat(
                    format="rgb24"
                )
                plane = frame.planes[0]

                def color(x):
                    offset = 135 * plane.line_size + 3 * x
                    rgb = bytes(plane)[offset : offset + 3]
                    return (
                        rgb.index(max(rgb)) if max(rgb) > 190 and sum(rgb) < 340 else -1
                    )

                return color(120), color(360)

        async with AsyncExitStack() as stack:
            sockets = {}
            for n in users:
                s = await api(n)
                sockets[n] = await stack.enter_async_context(
                    client.ws_connect(
                        f"{base}/media/1000{n}?call=" + s["call_id"], origin=base
                    )
                )
            for _ in range(80):
                for i, n in enumerate(users):
                    await sockets[n].send_bytes(
                        bytes([255 * (j == i) for j in range(3)] + [255]) * (480 * 270)
                    )
                await asyncio.sleep(0.12)
                seen = {n: await colors(n) for n in users}
                if seen == expected:
                    break
            assert seen == expected, seen
            status = await api(HOST)
            assert status["conference"]["frames"] > 0
            assert status["video"]["ssrc"] == initial["video"]["ssrc"]
            await api(HOST, "split", conference_id=cid)
            await wait(HOST, conference=None, can_merge=True)
            await wait(FIRST, remote_held=True)
            for _ in range(40):
                await sockets[HOST].send_bytes(b"\xff\0\0\xff" * (480 * 270))
                await asyncio.sleep(0.12)
                if await colors(SECOND) == (0, 0):
                    break
            else:
                raise AssertionError("Private full-frame video did not resume")
        cid = await merge()
        await api(HOST, "endconference", conference_id=cid)
        for n in users:
            await wait(n, state="Idle")
        print("PASS H.264 three-way camera views, audio clock, split and re-merge")


if __name__ == "__main__":
    asyncio.run(main())
