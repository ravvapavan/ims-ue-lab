"""Exercise the four default fixture accounts. Run only against the isolated lab."""

import json, os, time, urllib.request as u, urllib.error

root = "http://127.0.0.1:" + os.getenv("LAB_PORT", "8080")
assert json.load(u.urlopen(root + "/ues")) == [str(10001 + i) for i in range(4)]


def request(n, cmd="status", **body):
    req = u.Request(
        f"{root}/api/{10000+n}/{cmd}",
        None if cmd == "status" else json.dumps(body).encode(),
        {"Content-Type": "application/json"},
    )
    return json.load(u.urlopen(req, timeout=5))


def until(n, **fields):
    for _ in range(100):
        s = request(n)
        if all(s[k] == v for k, v in fields.items()):
            return s
        time.sleep(0.08)
    raise AssertionError(
        (n, fields, s["state"], [x.splitlines()[0] for x in s["log"][:5]])
    )


def dial(a, b, mode="audio"):
    request(a, "call", destination=str(10000 + b), mode=mode)
    until(b, state="Incoming", party=str(10000 + a))
    request(b, "answer")
    x = until(a, state="Connected", party=str(10000 + b))
    assert until(b, state="Connected")["call_id"] == x["call_id"]
    return x["call_id"]


ims = request(1)["network"]["mode"] == "ims"
for number in (
    "10001",
    "",
    "10002@other",
    "1\r\nHeader",
    123,
    None,
    *(() if ims else ("998877",)),
):
    try:
        request(1, "call", destination=number, mode="audio")
    except urllib.error.HTTPError as err:
        assert err.code in (400, 404)
    else:
        raise AssertionError(number)

first = dial(3, 1, "whiteboard")
until(3, dc="open")
request(2, "call", destination="10001", mode="audio")
assert until(1, waiting=True)["other_call"]["party"] == "10002"
request(1, "rejectwaiting")
until(2, state="Idle")
assert request(1)["call_id"] == first
second = dial(2, 4)
assert first != second
request(4, "dtmf", digits="11#")
request(3, "dtmf", digits="42")
time.sleep(1)
for n, expected in enumerate(["42", "11#", "", ""], 1):
    s = request(n)
    assert s["dtmf"]["received"] == expected and s["rx"] > 0
request(1, "end")
until(3, state="Idle")
assert request(4)["call_id"] == second
request(2, "end")
until(4, state="Idle")
dial(4, 3, "video")
until(4, state="Connected")
request(3, "end")
until(4, state="Idle")
if ims:
    request(1, "call", destination="+12025550123", mode="audio")
    s = until(1, state="Idle")
    assert any(
        "INVITE sip:+12025550123@ims.lab.invalid SIP/2.0" in msg for msg in s["log"]
    )
    assert any("404 Not Found" in msg for msg in s["log"])
print("PASS multi-UE concurrent dialogs, DC, DTMF, busy and arbitrary dialing")

# Both callers and callees can hold. Video and DC retain their sessions.
original = dial(1, 2, "video-whiteboard")
for n in (1, 2):
    until(n, dc="open")
request(2, "hold")
until(1, remote_held=True)
until(2, held=True)
time.sleep(0.2)
before = request(1)
time.sleep(0.25)
after = request(1)
assert before["tx"] == after["tx"] and before["video"]["tx"] == after["video"]["tx"]
assert after["dc"] == "open" and after["call_id"] == original
try:
    request(1, "dtmf", digits="9")
except urllib.error.HTTPError as err:
    assert err.code == 409
else:
    raise AssertionError("Held DTMF accepted")
request(2, "resume")
until(1, remote_held=False)
until(2, held=False)
time.sleep(0.4)
assert (
    request(1)["tx"] > after["tx"] and request(1)["video"]["tx"] > after["video"]["tx"]
)
request(3, "call", destination="10001", mode="audio")
until(1, waiting=True)
request(1, "acceptwaiting")
new = until(1, state="Connected", party="10003")
assert new["other_call"]["held"] and new["other_call"]["call_id"] == original
until(2, remote_held=True)
until(3, state="Connected")
request(4, "call", destination="10001", mode="audio")
until(4, state="Idle")
for target, held, expected in [(2, 3, original), (3, 2, new["call_id"])]:
    request(1, "swap")
    active = until(1, call_id=expected, held=False, dc_pending=False)
    assert active["other_call"]["held"]
    until(held, remote_held=True)
    until(target, remote_held=False)
    request(1, "dtmf", digits=str(target))
    time.sleep(0.4)
    assert request(target)["dtmf"]["received"] == str(target)
request(3, "end")
until(1, call_id=original, held=False, dc_pending=False, other_call=None, dc="open")
until(2, remote_held=False)
request(1, "second", destination="10004", mode="audio")
until(4, state="Incoming")
request(4, "reject")
until(1, call_id=original, held=False, dc_pending=False, other_call=None)
until(2, remote_held=False)
request(1, "hold")
until(1, held=True)
request(1, "second", destination="10004", mode="whiteboard")
until(4, state="Incoming")
request(4, "answer")
until(1, state="Connected", party="10004", dc="open")
until(4, dc="open")
assert request(2)["dc"] == "open"
request(2, "end")
until(1, other_call=None, state="Connected", party="10004")
request(1, "end")
for n in range(1, 5):
    until(n, state="Idle")
print("PASS hold, waiting, third-call rejection, swap, resume and second calls")

# Cancellation must release the waiting slot without a late switch or stray BYE.
anchor = dial(4, 2)
request(1, "call", destination="10004", mode="audio")
until(4, waiting=True)
request(1, "cancel")
until(1, state="Idle")
until(4, call_id=anchor, waiting=False, held=False)
request(4, "second", destination="10003", mode="audio")
until(3, state="Incoming")
request(4, "cancel")
until(3, state="Idle")
until(4, call_id=anchor, held=False, other_call=None, dc_pending=False)
until(2, remote_held=False)
request(4, "end")
until(2, state="Idle")
print("PASS waiting and outgoing cancellation")
