"""Only run against the isolated test proxy with its 15-second expiry."""

import json, os, time, urllib.request

base = "http://127.0.0.1:" + os.getenv("LAB_PORT", "8094")


def api(n, cmd="status"):
    data = None if cmd == "status" else b"{}"
    req = urllib.request.Request(
        f"{base}/api/1000{n}/{cmd}", data, {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=4) as r:
        return json.load(r)


def wait(n, check, timeout=8):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        s = api(n)
        if check(s):
            return s
        time.sleep(0.1)
    raise AssertionError(
        (n, s["state"], s["network"], [l.splitlines()[0] for l in s["log"][:6]])
    )


def registered(s):
    return s["network"]["registration"] == "Registered"


for n in (1, 2):
    s = wait(n, registered)
    assert s["state"] == "Idle" and s["network"]["dc_capable"]
    api(n, "deregister")
    wait(n, lambda s: s["network"]["registration"] == "Unregistered")
    api(n, "register")
    wait(n, registered)
print("PASS 401 registration and deregistration")
wait(1, lambda s: registered(s) and s["network"]["expires"] < 6, 16)
wait(1, lambda s: registered(s) and s["network"]["expires"] > 10, 8)
print("PASS automatic Contact expiry refresh")
for a, b in [(1, 2), (2, 1)]:
    api(a, "call")
    wait(b, lambda s: s["state"] == "Incoming")
    api(b, "answer")
    for n in (a, b):
        s = wait(n, lambda s: s["state"] == "Connected" and min(s["tx"], s["rx"]) >= 8)
        trace = "".join(s["log"])
        assert "response=" not in trace and "nonce=" not in trace
        if n == a:
            assert "407 Proxy" in trace and "Route: <sip:proxy:5060;lr>" in trace
        if s["network"]["sketch"]:
            wait(n, lambda s: s["dc"] == "open" and s["bdc"] == "Ready")
    api(a, "end")
    wait(b, lambda s: s["state"] == "Idle")
    print("PASS", a, "->", b, "407, service route, RTP, BYE and redaction")
