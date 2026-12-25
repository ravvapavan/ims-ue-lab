"""Run against an idle local lab (resets both UEs)."""

import os, json, time, urllib.request, urllib.error
from pathlib import Path


def api(n, op="status", body=None):
    url = f'http://127.0.0.1:{os.getenv("LAB_PORT","8092")}/api/1000{n}/{op}'
    req = urllib.request.Request(
        url,
        None if op in ("status", "script") else json.dumps(body or {}).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=4) as res:
        if op == "script":
            assert res.headers.get_content_type() == "text/javascript"
            return res.read()
        return json.load(res)


def wait(n, **expected):
    for _ in range(80):
        s = api(n)
        if all(s[k] == v for k, v in expected.items()):
            return s
        time.sleep(0.1)
    raise AssertionError((n, expected, s))


for n in [1, 2]:
    api(n, "reset")
for a, b in [(1, 2), (2, 1)]:
    api(a, "call")
    wait(b, state="Incoming")
    api(b, "answer")
    for n in [a, b]:
        wait(n, bdc="Ready", dc="open", dtls="connected")
        assert (
            api(n, "script")
            == (Path(__file__).parent / "app" / "sample.js").read_bytes()
        )
        for sid in (0, 10):
            assert any(f"BDC {sid} RX  HTTP 200" in line for line in api(n)["log"])
    time.sleep(0.25)
    strokes = []
    for x, y in [(a, b), (b, a)]:
        s = api(x)
        assert min(s["tx"], s["rx"]) > 4
        d = {
            "color": "#006f67",
            "width": 6,
            "pointList": [{"x": i, "y": x * i} for i in range(200)],
        }
        api(x, "draw", d)
        strokes.append(d)
        wait(y, board=strokes)
    api(a, "draw", {"clear": True})
    wait(b, board=[])
    api(b, "end")
    for n in (a, b):
        wait(n, state="Idle", bdc="Off", dc="closed")
        try:
            api(n, "script")
        except urllib.error.HTTPError as e:
            assert e.code == 404
        else:
            raise AssertionError("Sketch still available after BYE")
    print(
        a,
        "->",
        b,
        "PASS BDC 0 + 10, SIP, RTP, DTLS, stream 1000, two drawings, clear, BYE",
    )
api(1, "call")
wait(2, state="Incoming")
api(2, "reject")
wait(1, state="Idle")
print("PASS 486 rejection")
