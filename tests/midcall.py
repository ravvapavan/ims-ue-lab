"""Run only against an idle lab with both UEs DC capable."""

import json, os, time, urllib.request


def api(n, cmd="status", body=None):
    url = "http://127.0.0.1:" + os.getenv("LAB_PORT", "8099") + f"/api/1000{n}/" + cmd
    data = None if cmd == "status" else json.dumps(body or {}).encode()
    with urllib.request.urlopen(
        urllib.request.Request(url, data, {"Content-Type": "application/json"}),
        timeout=6,
    ) as res:
        return json.load(res)


def wait(n, **expected):
    for _ in range(120):
        s = api(n)
        if all(s[k] == v for k, v in expected.items()):
            return s
        time.sleep(0.07)
    raise AssertionError(
        (
            n,
            expected,
            s["state"],
            s["dc_error"],
            [v.splitlines()[0] for v in s["log"][:8]],
        )
    )


def step(n, action, mode):
    prev = [api(i) for i in (1, 2)]
    api(n, action)
    for i in (1, 2):
        wait(
            i,
            state="Connected",
            dc_mode=mode,
            dc_pending=False,
            bdc="Ready" if mode else "Off",
            dc="open" if mode == 2 else "closed",
        )
    time.sleep(0.16)
    for i, before in enumerate(prev, 1):
        s = api(i)
        assert s["call_id"] == before["call_id"] == call
        assert s["rtp_ssrc"] is not None and s["rtp_ssrc"] == before["rtp_ssrc"]
        assert s["tx"] > before["tx"] and s["rx"] > before["rx"]
        if before["video"]:
            v, old = s["video"], before["video"]
            assert v["ssrc"] == old["ssrc"] and v["peer_ssrc"] == old["peer_ssrc"]
            assert all(v[k] > old[k] for k in ("tx", "rx", "frames")), v
            assert not v["failure"] and not v["errors"] and not v["gaps"], v
        assert not s["dc_error"]
    print(n, action, "PASS RTP and dialog preserved", flush=True)


def frame(n):
    url = "http://127.0.0.1:" + os.getenv("LAB_PORT", "8099") + f"/api/1000{n}/frame"
    with urllib.request.urlopen(url, timeout=3) as response:
        data = response.read()
        assert data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9")
        return data


def switch_video(src, enable):
    before = {n: api(n) for n in (1, 2)}
    cmd = "upgrade" if enable else "downgrade"
    api(src, cmd)
    for n in (1, 2):
        prev = before[n]
        for _ in range(80):
            s = api(n)
            assert s["state"] == "Connected" and s["call_id"] == prev["call_id"]
            assert s["rtp_ssrc"] == prev["rtp_ssrc"] and not s["dc_error"], s[
                "dc_error"
            ]
            for key in ("dc_mode", "bdc", "dc", "board", "sent", "received", "dtls"):
                assert s[key] == prev[key], key
            if (
                not s["dc_pending"]
                and bool(s["video"]) == enable
                and (not enable or s["video"]["frames"] >= 3)
                and s["rx"] > prev["rx"]
                and s["tx"] > prev["tx"]
            ):
                break
            time.sleep(0.06)
        else:
            raise AssertionError((cmd, n, s["dc_error"]))
    if before[src]["dc_mode"] == 2:
        stroke = dict(
            pointList=[dict(x=25, y=10 + len(before[src]["board"]))],
            color="#4252bc",
            width=5,
        )
        api(src, "draw", stroke)
        wait(3 - src, board=before[src]["board"] + [stroke])
    print(
        "PASS",
        src,
        cmd,
        "preserved audio and DC level",
        before[src]["dc_mode"],
        flush=True,
    )


def tones(a, b, first, second):
    previous = [api(n)["dtmf"]["received"] for n in (a, b)]
    for n, digits in [(a, first), (b, second)]:
        assert api(n)["dtmf"]["payload"] == 101
        api(n, "dtmf", {"digits": digits, "call_id": call})
    for _ in range(70):
        pair = [api(n)["dtmf"] for n in (a, b)]
        if not any(d["pending"] for d in pair) and [d["received"] for d in pair] == [
            previous[0] + second,
            previous[1] + first,
        ]:
            print("PASS bidirectional DTMF", flush=True)
            return
        time.sleep(0.05)
    raise AssertionError(pair)


for a, b, mode in [
    (1, 2, "whiteboard"),
    (1, 2, "video"),
    (2, 1, "video-bootstrap"),
    (1, 2, "video-whiteboard"),
    (1, 2, "audio"),
    (2, 1, "bootstrap"),
]:
    print("Testing", mode, flush=True)
    assert all(api(n)["state"] == "Idle" for n in (1, 2))
    api(a, "call", {"mode": mode})
    offer = wait(b, state="Incoming")
    initial = 2 if mode.endswith("whiteboard") else int(mode.endswith("bootstrap"))
    assert offer["offered"] == initial and bool(offer["video"]) == mode.startswith(
        "video"
    )
    api(b, "answer")
    call = wait(a, state="Connected")["call_id"]
    for i in (1, 2):
        wait(i, state="Connected", bdc="Ready" if initial else "Off")
    assert all(not api(n)["dtmf"]["received"] for n in (a, b))
    tones(a, b, "11#", "*0")
    if mode.startswith("video"):
        for i in (a, b):
            for _ in range(50):
                v = api(i)["video"]
                if v["frames"] >= 3:
                    break
                time.sleep(0.1)
            assert v["frames"] >= 3 and v["peer_ssrc"] == api(3 - i)["video"]["ssrc"], v
            first = frame(i)
            time.sleep(0.2)
            assert first != frame(i)
    if not mode.startswith("video"):
        switch_video(a, True)
        switch_video(b, False)
    if not initial:
        step(b, "enable", 1)
    if initial != 2:
        step(a, "launch", 2)
    else:
        wait(a, dc="open")
    stroke = dict(pointList=[dict(x=20, y=40)], color="#006f67", width=6)
    api(a, "draw", stroke)
    wait(b, board=api(a)["board"])
    if mode.startswith("video"):
        switch_video(a, False)
        switch_video(b, True)
    else:
        switch_video(b, True)
        switch_video(a, False)
    tones(a, b, "9", "23")
    step(b, "close", 1)
    step(b, "launch", 2)
    step(a, "disable", 0)
    step(a, "enable", 1)
    step(b, "launch", 2)
    step(b, "disable", 0)
    api(b, "end")
    wait(a, state="Idle")
