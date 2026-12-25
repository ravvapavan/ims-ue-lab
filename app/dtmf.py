"""RFC 4733 events on the PCMA RTP clock. One instance per dialog."""

import re
import struct
from collections import deque

KEYS = "0123456789*#ABCD"


def negotiate(body):
    """Return the first supported audio event mapping and its allowed keys."""
    audio = next(
        (m for m in re.split(r"(?m)^m=", body)[1:] if m.startswith("audio ")), ""
    )
    if not audio:
        return None, ""
    fields = audio.splitlines()[0].split()
    if len(fields) < 4 or fields[1] == "0" or fields[2] != "RTP/AVP":
        return None, ""
    for pt in fields[3:]:
        if not re.fullmatch(r"9[6-9]|1[01]\d|12[0-7]", pt):
            continue
        if not re.search(
            rf"(?im)^a=rtpmap:{pt}[ \t]+telephone-event/8000(?:/1)?[ \t]*\r?$", audio
        ):
            continue
        fmt = re.search(rf"(?im)^a=fmtp:{pt}[ \t]+([^\r\n]+)", audio)
        events = set()
        for part in (fmt[1] if fmt else "0-15").split(","):
            match = re.fullmatch(r"(\d{1,3})(?:-(\d{1,3}))?", part.strip())
            if not match:
                break
            events.update(range(int(match[1]), min(16, int(match[2] or match[1]) + 1)))
        else:
            if events:
                return int(pt), "".join(KEYS[n] for n in sorted(events))
    return None, ""


def describe(sdp, pt, keys):
    if pt is None:
        return sdp
    fmt = "0-15" if keys == KEYS else ",".join(str(KEYS.index(k)) for k in keys)
    return sdp.replace("RTP/AVP 8\r\n", f"RTP/AVP 8 {pt}\r\n").replace(
        "a=ptime:",
        f"a=rtpmap:{pt} telephone-event/8000\r\na=fmtp:{pt} {fmt}\r\na=ptime:",
    )


class Events:
    def __init__(self, pt=None, keys=""):
        self.pt, self.keys = pt, keys
        self.queue = deque()
        self.seen = deque(maxlen=128)
        self.received = ""
        self.tick = 0

    def enqueue(self, digits):
        if (
            not isinstance(digits, str)
            or not 1 <= len(digits) <= 32
            or any(k not in self.keys for k in digits)
        ):
            raise ValueError("Use 1–32 negotiated DTMF keys")
        if len(self.queue) + len(digits) > 64:
            raise ValueError("DTMF queue full")
        self.queue.extend(digits)

    def packet(self, stamp):
        # 20 ms ticks. End at 160 ms, repeat final report twice during 100 ms gap.
        if not self.queue:
            return
        i = self.tick
        self.tick = (i + 1) % 13
        if i == 0:
            self.start = stamp
        if i == 12:
            self.queue.popleft()
        if i < 10:
            return (
                self.pt | (128 if i == 0 else 0),
                self.start,
                struct.pack(
                    "!BBH",
                    KEYS.index(self.queue[0]),
                    10 | (128 if i >= 7 else 0),
                    160 * min(i + 1, 8),
                ),
            )

    def receive(self, data):
        if (
            self.pt is None
            or len(data) < 16
            or data[0] >> 6 != 2
            or data[1] & 127 != self.pt
        ):
            return
        offset = 12 + 4 * (data[0] & 15)
        if data[0] & 16:
            if len(data) < offset + 4:
                return
            offset += 4 + 4 * int.from_bytes(data[offset + 2 : offset + 4], "big")
        end = len(data)
        if data[0] & 32:
            if not data[-1]:
                return
            end -= data[-1]
        if end - offset != 4:
            return
        code, flags, duration = struct.unpack("!BBH", data[offset:end])
        identity = (data[4:12], code)  # timestamp and SSRC survive end repeats
        if (
            code < 16
            and KEYS[code] in self.keys
            and duration
            and identity not in self.seen
        ):
            self.seen.append(identity)
            self.received = (self.received + KEYS[code])[-128:]
