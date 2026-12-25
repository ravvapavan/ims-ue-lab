"""Synthetic browser media test. Run against an idle two-UE DC lab."""

import asyncio, os
from aiohttp import ClientSession, WSMsgType
import av

base = "http://127.0.0.1:" + os.getenv("LAB_PORT", "8103")


async def main(video):
    async with ClientSession(raise_for_status=True) as client:

        async def api(n, cmd="status", **data):
            url = f"{base}/api/1000{n}/{cmd}"
            async with (
                client.get(url) if cmd == "status" else client.post(url, json=data)
            ) as r:
                return await r.json()

        async def wait(n, **fields):
            for _ in range(100):
                s = await api(n)
                if all(s[k] == v for k, v in fields.items()):
                    return s
                await asyncio.sleep(0.05)
            raise AssertionError((s["state"], s["dc_error"], fields))

        async def pixel(n):
            async with client.get(f"{base}/api/1000{n}/frame") as r:
                frame = av.CodecContext.create("mjpeg", "r").decode(
                    av.Packet(await r.read())
                )[0]
                return bytes(frame.reformat(format="rgb24").planes[0])[:3]

        for n in (1, 2):
            assert (await api(n))["state"] == "Idle"
        await api(1, "call", mode="video" if video else "audio")
        await wait(2, state="Incoming")
        await api(2, "answer")
        old = {n: await wait(n, state="Connected") for n in (1, 2)}
        call = old[1]["call_id"]
        sockets = {}
        tasks = []
        hits = {1: 0, 2: 0}
        samples = {1: bytes([0x82, 0x02]) * 80, 2: bytes([0x94, 0x14]) * 80}

        async def feed(n, ws):
            frame = bytes([255 if n == 1 else 0, 255 if n == 2 else 0, 0, 255]) * (
                480 * 270
            )
            i = 0
            while True:
                if video and i % 6 == 0:
                    await ws.send_bytes(frame)
                await ws.send_bytes(samples[n])
                i += 1
                await asyncio.sleep(0.02)

        async def read(n, ws):
            async for msg in ws:
                if msg.type == WSMsgType.BINARY and msg.data == samples[3 - n]:
                    hits[n] += 1

        try:
            for n in (1, 2):
                ws = sockets[n] = await client.ws_connect(
                    f"{base}/media/1000{n}?call={call}", origin=base
                )
                await ws.send_str("listen")
                tasks.extend(
                    [asyncio.create_task(feed(n, ws)), asyncio.create_task(read(n, ws))]
                )
            await asyncio.sleep(0.8)
            for src, cmd, stage in [
                (2, "enable", 1),
                (1, "launch", 2),
                (2, "downgrade" if video else "upgrade", 2),
                (1, "upgrade" if video else "downgrade", 2),
                (2, "disable", 0),
                (1, "enable", 1),
                (2, "launch", 2),
                (1, "disable", 0),
            ]:
                before = hits.copy()
                await api(src, cmd)
                for n in (1, 2):
                    await wait(
                        n,
                        dc_pending=False,
                        dc_mode=stage,
                        bdc="Ready" if stage else "Off",
                        dc="open" if stage == 2 else "closed",
                    )
                if cmd in ("upgrade", "downgrade"):
                    video = cmd == "upgrade"
                await asyncio.sleep(0.45)
                for n in (1, 2):
                    s = await api(n)
                    assert (
                        s["live"] == dict(camera=video, microphone=True, speaker=True)
                        and hits[n] > before[n]
                    ), (
                        s["live"],
                        hits,
                    )
                    assert s["rtp_ssrc"] == old[n]["rtp_ssrc"]
                    if not video:
                        old[n] = s
                        assert s["video"] is None
                        continue
                    assert s["video"]["frames"] > 0
                    if cmd != "upgrade":
                        assert (
                            s["video"]["ssrc"] == old[n]["video"]["ssrc"]
                            and s["video"]["frames"] > old[n]["video"]["frames"]
                        )
                    color = await pixel(n)
                    assert color[2 - n] > 210 and color[n - 1] < 40, color
                    old[n] = s
                print("PASS", src, cmd, hits, flush=True)
            for task in tasks[::2]:
                task.cancel()
            await asyncio.gather(*tasks[::2], return_exceptions=True)
            for ws in sockets.values():
                await ws.send_str("pattern")
                await ws.send_str("mute")
            await asyncio.sleep(0.35)
            for n in (1, 2):
                s = await api(n)
                assert not s["live"]["microphone"] and not s["live"]["camera"]
                if not video:
                    continue
                assert s["video"]["frames"] > old[n]["video"]["frames"]
                assert (
                    len(await (await client.get(f"{base}/api/1000{n}/frame")).read())
                    > 6000
                )
            print("PASS fallback to pattern and silence")
        finally:
            if (await api(1))["state"] == "Connected":
                await api(1, "end")
            await wait(2, state="Idle")
            for task in tasks[::2]:
                task.cancel()
            await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 5)
            assert all(ws.closed for ws in sockets.values())
            print("PASS hang-up closes browser connections")


asyncio.run(main(False))
asyncio.run(main(True))
