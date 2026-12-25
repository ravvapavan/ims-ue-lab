"""Exercise a four- to eight-party conference in a provisioned lab."""

import asyncio, os
from aiohttp import ClientSession


async def multiparty():
    base = "http://127.0.0.1:" + os.getenv("LAB_PORT", "8080")
    count = int(os.getenv("TEST_PARTICIPANTS", "4"))
    host = 2
    participants = [2, 1, *range(3, count + 1)]
    async with ClientSession() as client:

        async def api(n, cmd="status", expected=200, **data):
            url = f"{base}/api/{10000+n}/{cmd}"
            async with (
                client.get(url) if cmd == "status" else client.post(url, json=data)
            ) as r:
                assert r.status == expected, (n, cmd, r.status, await r.text())
                if expected == 200:
                    return await r.json()

        async def wait(n, **fields):
            for _ in range(300):
                s = await api(n)
                if all(s[k] == v for k, v in fields.items()):
                    return s
                await asyncio.sleep(0.08)
            raise AssertionError(
                (n, fields, s["state"], s["conference"], s["dc_error"])
            )

        async def answer(n):
            await wait(n, state="Incoming")
            await api(n, "answer")
            await wait(n, state="Connected")
            return (
                await wait(
                    host,
                    state="Connected",
                    party="10003" if n == 3 else "10001",
                    conference_pending=None,
                )
                if n < 4
                else await wait(host, conference_pending=None)
            )

        await api(host, "call", destination="10001", mode="audio")
        await answer(1)
        await api(host, "second", destination="10003", mode="audio")
        await answer(3)
        await api(host, "merge")
        s = await wait(host, conference_pending=None)
        cid = s["conference"]["id"]
        assert s["conference"]["limit"] == count

        async def command(cmd, **data):
            await api(host, cmd, conference_id=cid, **data)
            return await wait(host, conference_pending=None)

        s = await command("share")
        assert s["conference"]["whiteboard"] == "open", s["conference"]
        room = s["shared_board"]["room"]
        items = []

        async def draw(n):
            item = dict(pointList=[dict(x=n, y=12)], color="#006f67", width=6)
            await api(n, "draw", room=room, item=item)
            items.append(item)
            await wait(host, shared_board=dict(room=room, items=items))

        await draw(1)
        await api(host, "invite", conference_id=cid, destination="10003", expected=409)
        for n in participants[3:]:
            await api(host, "invite", conference_id=cid, destination=str(10000 + n))
            s = await answer(n)
            assert len(s["conference"]["members"]) == n, s["conference"]
            assert not s["conference"]["board_error"], s["conference"]
            await wait(n, shared_board=dict(room=room, items=items))
            await draw(n)
        await api(host, "invite", conference_id=cid, destination="10009", expected=409)
        await api(host, "split", conference_id=cid, expected=409)
        before = {n: await api(n) for n in participants}
        s = await command("upgrade")
        assert s["conference"]["kind"] == "video", s["conference"]
        for n in participants:
            await draw(n)
        for n in participants:
            s = await wait(n, shared_board=dict(room=room, items=items))
            assert s["rtp_ssrc"] == before[n]["rtp_ssrc"] and s["rx"] > before[n]["rx"]
            for _ in range(80):
                s = await api(n)
                if s["video"]["frames"] > 1:
                    break
                await asyncio.sleep(0.1)
            assert s["video"]["frames"] > 1, s["video"]
        # Use actual decoded pictures to verify every tile, including the host
        # gallery. Slot order follows the roster, excluding the viewer.
        import av
        from contextlib import AsyncExitStack

        decoder = av.CodecContext.create("mjpeg", "r")
        colors = {
            n: bytes(240 if (n - 1) & bit else 24 for bit in (1, 2, 4))
            for n in participants
        }
        order = [
            int(m["number"]) - 10000 for m in (await api(host))["conference"]["members"]
        ]
        cols = 2 if count <= 5 else 3
        height = 134 if cols == 2 else 90
        top = (270 - height * ((count - 2) // cols + 1)) // 2

        async def verify_view(n):
            async with client.get(f"{base}/api/{10000+n}/frame") as reply:
                if reply.status == 404:
                    return False
                frame = decoder.decode(av.Packet(await reply.read()))[0].reformat(
                    format="rgb24"
                )
                plane = frame.planes[0]
                buf = memoryview(plane)
                for i, peer in enumerate(x for x in order if x != n):
                    row, col = divmod(i, cols)
                    offset = (
                        top + row * height + height // 2
                    ) * plane.line_size + 3 * (col * 480 // cols + 240 // cols)
                    if any(
                        abs(x - y) > 40
                        for x, y in zip(buf[offset : offset + 3], colors[peer])
                    ):
                        return False
                return True

        async with AsyncExitStack() as stack:
            cams = {
                n: await stack.enter_async_context(
                    client.ws_connect(
                        f"{base}/media/{10000+n}?call=" + before[n]["call_id"],
                        origin=base,
                    )
                )
                for n in participants
            }
            for _ in range(40):
                for n in participants:
                    await cams[n].send_bytes((colors[n] + b"\xff") * (480 * 270))
                await asyncio.sleep(0.18)
                views = await asyncio.gather(*(verify_view(n) for n in participants))
                if all(views):
                    break
            assert all(views), views
        print("PASS", count * (count - 1), "remote video tiles")
        await command("mute", member=before[4]["call_id"], muted=True)
        await api(3, "end")
        await wait(3, state="Idle")
        s = await wait(host, party="10001")
        assert len(s["conference"]["members"]) == count - 1
        await draw(4)
        await wait(1, shared_board=dict(room=room, items=items))
        s = await command("downgrade")
        assert s["conference"]["kind"] == "audio"
        await command("endconference")
        for n in participants:
            await wait(n, state="Idle")
        print(
            "PASS",
            count,
            "participants, invite limit, shared replay, audio/video, host leg departure and cleanup",
        )


if __name__ == "__main__":
    asyncio.run(multiparty())
