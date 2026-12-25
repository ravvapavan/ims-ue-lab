"""Local bootstrap links. The lab control API substitutes for IMS AS allocation."""

import asyncio, hashlib, settings
import json
import os
import re
import socket
from pathlib import Path

from aiohttp import ClientSession, ClientTimeout
from aiortc import (
    RTCCertificate,
    RTCDataChannel,
    RTCDataChannelParameters,
    RTCSctpTransport,
)
from aiortc.rtcdtlstransport import RTCDtlsParameters, RTCDtlsFingerprint

SCRIPT = Path(__file__).with_name("sample.js").read_bytes()
MF = os.getenv("MF", "127.0.0.1")


class Link:
    def __init__(self, wire, dtls, server=False):
        self.wire = wire
        self.server = server
        self.dtls = dtls(wire, [RTCCertificate.generateCertificate()])
        self.channels = {}
        self.sctp = None

    def description(self):
        fp = self.dtls.getLocalParameters().fingerprints[0]
        ip, port = self.wire.socket.get_extra_info("sockname")[:2]
        return "\r\n".join(
            [
                "v=0",
                f"o=- 1 1 IN IP4 {ip}",
                "s=Local BDC",
                f"c=IN IP4 {ip}",
                "t=0 0",
                f"m=application {port} UDP/DTLS/SCTP webrtc-datachannel",
                "a=setup:" + ("passive" if self.server else "actpass"),
                f"a=fingerprint:{fp.algorithm} {fp.value}",
                "a=sctp-port:5000",
                'a=dcmap:0 subprotocol="http"',
                'a=dcmap:10 subprotocol="http"',
                "",
            ]
        )

    async def connect(self, sdp, on_request=None):
        for sid in (0, 10):
            if f'a=dcmap:{sid} subprotocol="http"' not in sdp:
                raise ValueError("Bootstrap mapping missing")
        match = re.search(r"a=fingerprint:(\S+) (\S+)", sdp)
        fingerprint = RTCDtlsFingerprint(*match.groups())
        await self.dtls.start(RTCDtlsParameters(fingerprints=[fingerprint]))
        if self.dtls.state != "connected":
            raise ConnectionError("BDC DTLS failed")
        self.sctp = RTCSctpTransport(self.dtls)
        for sid in (0, 10):
            channel = RTCDataChannel(
                self.sctp,
                RTCDataChannelParameters(
                    label="", protocol="http", negotiated=True, id=sid
                ),
            )
            self.channels[sid] = channel
            if on_request:
                channel.on("message", lambda raw, c=channel: on_request(c, raw))
        await self.sctp.start(self.sctp.getCapabilities(), 5000)
        while any(c.readyState != "open" for c in self.channels.values()):
            await asyncio.sleep(0.02)

    async def close(self):
        try:
            if self.sctp:
                await self.sctp.stop()
            await self.dtls.stop()
        finally:
            self.wire.socket.close()

    async def get(self, sid, path, note):
        channel = self.channels[sid]
        reply = asyncio.get_running_loop().create_future()
        channel.once(
            "message", lambda data: None if reply.done() else reply.set_result(data)
        )
        note(f"BDC {sid} TX  GET {path}")
        channel.send(f"GET {path} HTTP/1.1\r\nHost: lab.local\r\n\r\n".encode())
        head, body = (await asyncio.wait_for(reply, 14)).split(b"\r\n\r\n", 1)
        if not head.startswith(b"HTTP/1.1 200 "):
            raise ValueError(
                "BDC response: " + head.split(b"\r\n")[0].decode("ascii", "replace")
            )
        if int(re.search(rb"Content-Length: (\d+)", head)[1]) != len(body):
            raise ValueError("Invalid bootstrap response")
        note(f"BDC {sid} RX  HTTP 200 · {len(body)} bytes")
        return body


async def bootstrap(ue, identity, link):
    ip = socket.gethostbyname(MF)
    ue.application = None
    ue.bdc = "Opening"
    url = f"http://{MF}:8110/session/{identity}?slot={ue.slot}"
    async with ClientSession(timeout=ClientTimeout(total=4)) as client:
        try:
            offer = link.description()
            ue.note("BDC local offer (lab API)\n" + offer)
            async with client.post(
                url, json={"sdp": offer, "call": ue.call}
            ) as response:
                response.raise_for_status()
                answer = (await response.json())["sdp"]
            ue.note("BDC local answer (lab API)\n" + answer)
            dest = int(re.search(r"m=application (\d+)", answer)[1])
            # Wire is already bound. Route only to the known MF and its assigned port.
            link.wire.destination = (ip, dest)
            await asyncio.wait_for(link.connect(answer), 10)
            profile = json.loads(await link.get(10, "/profile", ue.note))
            if profile["owner"] != identity:
                raise ValueError("Unexpected profile")
            script = await link.get(0, "/sample.js", ue.note)
            cfg = settings.load()["ims"]
            expected = cfg.get("dc_sha256") or hashlib.sha256(SCRIPT).hexdigest()
            if hashlib.sha256(script).hexdigest() != expected:
                raise ValueError("Whiteboard SHA-256 mismatch. Module blocked.")
            ue.note(
                "BDC 0 verified whiteboard · "
                + ("DC server" if cfg.get("dc_url") else "bundled")
                + " · SHA-256 "
                + expected
            )
            ue.application = script
            ue.bdc = "Ready"
            while link.dtls.state == "connected":
                await asyncio.sleep(0.5)
            raise ConnectionError("MF closed")
        except Exception as exc:
            ue.bdc = "Failed"
            ue.note("BDC error " + repr(exc))
        finally:
            ue.application = None
            try:
                async with client.delete(url, params={"call": ue.call}):
                    pass
            except Exception:
                pass
