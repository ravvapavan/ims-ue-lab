"""Provisioned lab peers. Direct SIP/UDP, PCMA silence, SCTP over DTLS."""

import asyncio, json, os, re, secrets, socket, struct, time
from collections import deque
from pathlib import Path
import video, live, dashboard, dtmf, shared_board, screen
from channels import Channels, level
from ims import endpoint
import settings
import trace_log
from lines import Lines, media_port
from ims import config
from aiohttp import web, ClientSession
from aiortc import (
    RTCCertificate,
    RTCDtlsTransport,
    RTCDataChannel,
    RTCDataChannelParameters,
    RTCSctpTransport,
)
from aiortc.rtcdtlstransport import RTCDtlsParameters, RTCDtlsFingerprint

ROOT = Path(__file__).parent
side = int(os.getenv("SIDE", "0"))
ids = [str(10001 + i) for i in range(settings.count)]
me, other = ids[side], ids[0 if side else 1]
local = os.getenv("LOCAL", "127.0.0.1")
peer = os.getenv("PEER", "127.0.0.1")
base = 5060 + 10 * side
capacity = settings.capacity
prefix = os.getenv("UE_PEER_PREFIX", "")


def host(index):
    return prefix + settings.keys[index] if prefix else peer


def control(target):
    index = ids.index(target)
    return f"{host(index)}:{web_base+index}"


web_base = int(os.getenv("UE_WEB_BASE", "8080"))
port = web_base + side


class Wire(asyncio.DatagramProtocol):
    # Interface used by aiortc 1.14 DTLS in place of ICE on this fixed link.
    def __init__(self, role=None):
        self.role = role
        self.destination = None
        self.queue = asyncio.Queue(512)

    def connection_made(self, transport):
        self.socket = transport

    def datagram_received(self, data, addr):
        if self.destination and addr != self.destination:
            return
        if not self.queue.full():
            self.queue.put_nowait(data)

    async def _recv(self):
        return await self.queue.get()

    async def _send(self, data):
        self.socket.sendto(data, self.destination)


class Signalling(Wire):
    def datagram_received(self, data, addr):
        if not self.queue.full():
            self.queue.put_nowait((data, addr))


class LabDTLS(RTCDtlsTransport):
    # aiortc 1.14 reads only 1500 bytes. Flush whole flights on local UDP.
    async def _write_ssl(self):
        from OpenSSL import SSL

        try:
            while True:
                data = self._ssl.bio_read(65507)
                if not data:
                    return
                await self.transport._send(data)
        except SSL.WantReadError:
            return


class UE(Channels):
    wire_type = Wire
    dtls_type = LabDTLS
    identity = me

    def __init__(self):
        self.slot = 0
        self.live = live.Live()
        self.ims = config(side) if __name__ == "__main__" else None
        self.party = ""
        self.video = None
        self.peer_video = None
        self.init_channels()
        self.events = dtmf.Events()
        self.state = "Idle"
        self.bdc = "Off"
        self.application = None
        self.log = deque(maxlen=60)
        self.board = deque(maxlen=2000)
        self.tasks = []
        self.call = ""
        self.dc = self.dtls = self.sctp = None
        self.tx = self.rx = self.sent = self.received = 0
        self.lock = asyncio.Lock()

    def note(self, msg, peer=None):
        msg = trace_log.redact(msg)
        self.log.appendleft(time.strftime("%H:%M:%S ") + msg)
        if self.ims and msg.startswith(("TX ", "RX ")):
            peer = self.ims.proxy
        local_addr = (self.ip, self.ims.ports[0] if self.ims else base) if peer else None
        trace_log.emit(side, self.slot, "ims" if self.ims else "direct", msg, local_addr, peer)

    async def wire(self, offset, role=None):
        if self.ims:
            idx = offset // 2
            return (
                await asyncio.get_running_loop().create_datagram_endpoint(
                    lambda: Wire(role),
                    local_addr=(self.ip, self.ims.ports[idx]),
                    remote_addr=None if offset else self.ims.proxy,
                )
            )[1]
        return (
            await asyncio.get_running_loop().create_datagram_endpoint(
                (lambda: Wire(role)) if offset else Signalling,
                local_addr=(
                    self.ip,
                    media_port(side, self.slot, offset // 2 - 1, base + offset),
                ),
            )
        )[1]

    async def init(self):
        if self.ims:
            self.ip = socket.gethostbyname(self.ims.account.get("local_ip") or local)
            self.ims.bind(self)
            self.sig = await self.wire(0)
            self.lines = Lines(self, [self] + [UE() for _ in range(capacity - 2)], side)
            self.listener = asyncio.create_task(self.listen())
            self.note(f"IMS SIP ready local={self.ip}:{self.ims.ports[0]} "
                      f"proxy={self.ims.proxy[0]}:{self.ims.proxy[1]}")
            if self.ims.cfg["auto_register"]:
                self.ims.register()
            return
        self.ip = socket.gethostbyname(local)
        profile = settings.load()
        self.numbers = [str(profile[k]["subscriber"]) for k in settings.keys]
        if not all(re.fullmatch(r"\+?[0-9]{1,32}", n) for n in self.numbers):
            self.numbers = ids  # Legacy Compose profiles can have nonnumeric SIP users.
        self.uri = f"sip:{self.numbers[side]}@{self.ip}:{base}"
        self.sig = await self.wire(0)
        self.lines = Lines(self, [self] + [UE() for _ in range(capacity - 2)], side)
        self.listener = asyncio.create_task(self.listen())
        self.note("Direct SIP ready on " + self.uri)

    def select_direct(self, index, address):
        self.dest, self.remote = address
        self.party = self.numbers[index]
        self.target = f"sip:{self.party}@{self.dest}:{self.remote}"

    def direct_address(self, index):
        return socket.gethostbyname(host(index)), 5060 + 10 * index

    async def prepare(self, caller, body=""):
        self.init_channels()
        self.ssrc = None
        self.cancelling = False
        self.caller = caller
        self.tag = secrets.token_hex(5)
        self.rtag = ""
        self.board.clear()
        self.tx = self.rx = self.sent = self.received = 0
        self.audio = await self.wire(2)
        addr = self.ims.ip if self.ims else self.ip
        audio_port = (
            self.ims.ports[1] if self.ims else media_port(side, self.slot, 0, base + 2)
        )
        self.audio_sdp = f"v=0\r\no=- {secrets.randbits(48)} VERSION IN IP4 {addr}\r\ns=UE Lab\r\nc=IN IP4 {addr}\r\nt=0 0\r\nm=audio {audio_port} RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\na=ptime:20\r\na=sendrecv\r\n"
        self.audio_base = self.audio_sdp
        self.mapping = (101, dtmf.KEYS) if caller else dtmf.negotiate(body)
        self.audio_sdp = dtmf.describe(self.audio_base, *self.mapping)
        try:
            want_video = self.with_video if caller else bool(video.destination(body))
            if want_video:
                self.video = await self.allocate_video()
            if want_video or (not caller and "m=video " in body):
                self.video_slot = 0
            wanted = (self.initial if caller else level(body)) if self.supported else 0
            self.sdp = await self.description(
                wanted, caller, body.count("m=application ")
            )
        except Exception:
            await self.reset()
            raise

    def send(self, kind, req=None, body="", address=None):
        if req:
            start = "SIP/2.0 " + kind
            to = req["To"]
            if ";tag=" not in to:
                to += ";tag=" + self.tag
            fields = dict(Via=req["Via"], From=req["From"], To=to, CSeq=req["CSeq"])
        else:
            start = f"{kind} {self.target} SIP/2.0"
            fields = dict(
                Via=f"SIP/2.0/UDP {self.ip}:{base};branch=z9hG4bK{secrets.token_hex(7)}",
                From=f"<{self.uri}>;tag={self.tag}",
                To=f"<{self.target}>" + (";tag=" + self.rtag if self.rtag else ""),
                CSeq=f"{self.seq+int(kind=='BYE')} {kind}",
            )
            if kind == "INVITE":
                self.invite_via = fields["Via"]
            if kind == "CANCEL":
                fields["Via"] = self.invite_via
            fields["Max-Forwards"] = 70
        fields["Call-ID"] = req["Call-ID"] if req else self.call
        fields["Contact"] = f"<{self.uri}>"
        if body:
            fields["Content-Type"] = "application/sdp"
        fields["Content-Length"] = len(body.encode())
        packet = "\r\n".join(
            [start, *(f"{k}: {v}" for k, v in fields.items()), "", body]
        )
        self.sig.socket.sendto(packet.encode(), address or (self.dest, self.remote))
        self.note("TX  " + packet, address or (self.dest, self.remote))

    async def listen(self):
        while True:
            incoming = await self.sig._recv()
            if self.ims:
                data = incoming
            else:
                data, address = incoming
            try:
                async with self.lock:
                    if changing and data.startswith(b"INVITE "):
                        continue
                    packet = data.decode()
                    await self.lines.dispatch(packet, None if self.ims else address)
            except Exception as e:
                self.note("Signalling error " + repr(e))

    async def direct(self, packet, address):
        head, body = packet.split("\r\n\r\n", 1)
        line, *rows = head.split("\r\n")
        h = dict(row.split(": ", 1) for row in rows)
        if line.startswith("INVITE ") and (
            self.state == "Idle" or h["Call-ID"] != self.call
        ):
            index, remainder = divmod(address[1] - 5060, 10)
            if (
                remainder
                or index == side
                or not 0 <= index < len(ids)
                or address != self.direct_address(index)
            ):
                return
            if self.state != "Idle":
                self.send("486 Busy Here", h, address=address)
                return
            self.select_direct(index, address)
        elif self.state == "Idle" or address != (self.dest, self.remote):
            return
        self.note("RX  " + packet, address)
        if await self.midcall(line, h, body):
            return
        if line.startswith("INVITE ") and self.state == "Idle":
            try:
                await self.prepare(False, body)
            except (ValueError, OSError):
                self.call = h["Call-ID"]
                self.send("488 Not Acceptable Here", h)
                self.call = ""
                return
            self.call, self.invite, self.answer = h["Call-ID"], h, body
            self.rtag = h["From"].split(";tag=")[1]
            self.state = "Incoming"
            self.send("180 Ringing", h)
            self.arm_setup()
        elif h["Call-ID"] == self.call:
            if (
                line.startswith("SIP/2.0 200")
                and self.state == "Calling"
                and h["CSeq"].endswith("INVITE")
            ):
                self.rtag = h["To"].split(";tag=")[1]
                self.send("ACK")
                if self.cancelling:
                    self.send("BYE")
                    await self.reset()
                    return
                self.start(body)
            elif line.startswith("CANCEL ") and self.state == "Incoming":
                self.send("200 OK", h)
                self.send("487 Request Terminated", self.invite)
                await self.reset()
            elif line.startswith("ACK ") and self.state == "Answering":
                self.start(self.answer)
            elif line.startswith("BYE "):
                self.send("200 OK", h)
                await self.reset()
            elif (
                line.startswith(("SIP/2.0 486", "SIP/2.0 487", "SIP/2.0 488"))
                and self.state == "Calling"
            ):
                self.send("ACK")
                await self.reset()

    def set_media(self, wire, addr, offset):
        if not self.ims and addr not in [
            (
                self.dest,
                media_port(
                    (self.remote - 5060) // 10, i, offset // 2 - 1, self.remote + offset
                ),
            )
            for i in range(capacity - 1)
        ]:
            raise ValueError("Unexpected lab media endpoint")
        wire.destination = addr

    def arm_setup(self):
        async def expire(call):
            await asyncio.sleep(64)
            async with self.lock:
                if self.call == call and self.state in (
                    "Calling",
                    "Incoming",
                    "Answering",
                ):
                    self.note("Call setup timeout")
                    await self.reset()

        self.setup_timer = asyncio.create_task(expire(self.call))

    def stop_setup(self):
        timer = getattr(self, "setup_timer", None)
        if timer and timer != asyncio.current_task():
            timer.cancel()
        self.setup_timer = None

    def start(self, body):
        self.stop_setup()
        self.state = "Connected"
        self.peer_audio = endpoint(body, "audio")
        self.set_media(self.audio, self.peer_audio, 2)
        pt, keys = dtmf.negotiate(body)
        if pt != self.mapping[0]:
            pt, keys = None, ""
        self.events = dtmf.Events(pt, keys)
        negotiated = dtmf.describe(self.audio_base, pt, keys)
        # Preserve the negotiated audio section across video and DC re-INVITEs.
        self.sdp = self.sdp.replace(
            self.audio_sdp.split("m=audio")[1], negotiated.split("m=audio")[1], 1
        )
        self.audio_sdp = negotiated
        self.tasks = [
            asyncio.create_task(self.rtp()),
            asyncio.create_task(self.read_audio()),
        ]
        if self.video:
            try:
                self.start_video(video.destination(body))
            except ValueError as exc:
                self.note(str(exc))
                self.video.wire.socket.close()
                self.video = None
                self.peer_video = None
                self.sdp = re.sub(r"m=video \d+ ", "m=video 0 ", self.sdp)
        try:
            self.activate(min(level(body), level(self.sdp)), body)
        except Exception as exc:
            self.error = "DC setup failed: " + str(exc)
            self.note(self.error)

        self.lines.connected(self)

    async def allocate_video(self):
        return video.Video(await self.wire(6), side, self.note, self.live)

    def start_video(self, destination):
        if not destination:
            raise ValueError("Video declined")
        self.peer_video = destination
        self.set_media(self.video.wire, destination, 6)
        self.note(f"H.264 RTP destination {destination}")
        self.video_tasks = [
            asyncio.create_task(self.video.run(worker))
            for worker in (self.video.send, self.video.receive)
        ]

    async def stop_video(self):
        for task in self.video_tasks:
            task.cancel()
        await asyncio.gather(*self.video_tasks, return_exceptions=True)
        self.video_tasks = []
        if self.video:
            self.video.wire.socket.close()
        self.video = self.peer_video = None
        self.live.rgba = None

    async def rtp(self):
        seq, stamp, ssrc = (
            secrets.randbits(16),
            secrets.randbits(32),
            secrets.randbits(32),
        )
        self.ssrc = ssrc
        while True:
            if self.held or self.remote_held:
                await asyncio.sleep(0.02)
                continue
            bridge = self.lines.bridge
            sample = bridge.sample(self) if bridge else self.live.sample()
            event = self.events.packet(stamp)
            if event:
                payload, onset, report = event
                await self.audio._send(
                    struct.pack("!BBHII", 128, payload, seq, onset, ssrc) + report
                )
                seq = (seq + 1) % 65536
                if self.events.tick <= 8:
                    stamp = (stamp + 160) % 4294967296
                    await asyncio.sleep(0.02)
                    continue
            header = struct.pack("!BBHII", 128, 8, seq, stamp, ssrc)
            await self.audio._send(header + sample)
            self.tx += 1
            seq, stamp = (seq + 1) % 65536, (stamp + 160) % 4294967296
            await asyncio.sleep(0.02)

    async def read_audio(self):
        while True:
            data = await self.audio._recv()
            if self.held or self.remote_held:
                continue
            if len(data) == 172 and data[:2] == b"\x80\x08":
                self.rx += 1
                if self.lines.bridge:
                    self.lines.bridge.receive(self, data[12:])
                else:
                    self.live.receive_audio(data[12:])
            else:
                self.events.receive(data)

    async def connect(self, body):
        try:
            for expected in (
                []
                if self.ims
                else [
                    f"c=IN IP4 {self.dest}",
                    f"m=application {self.link.destination[1]} ",
                    "a=sctp-port:5000",
                    "a=dcmap:1000 ",
                ]
            ):
                if expected not in body:
                    raise ValueError(expected)
            fp = RTCDtlsFingerprint(
                *re.search(r"a=fingerprint:(\S+) (\S+)", body).groups()
            )
            await asyncio.wait_for(
                self.dtls.start(RTCDtlsParameters(fingerprints=[fp])), 10
            )
            if self.dtls.state != "connected":
                raise RuntimeError("DTLS failed")
            self.sctp = RTCSctpTransport(self.dtls)
            self.dc = RTCDataChannel(
                self.sctp,
                RTCDataChannelParameters(label="Sketch", negotiated=True, id=1000),
            )
            self.dc.on("message", self.receive)
            self.dc.on("open", lambda: self.note("SCTP 1000 open"))
            sctp_port = int(re.search(r"a=sctp-port:(\d+)", body)[1])
            await self.sctp.start(self.sctp.getCapabilities(), sctp_port)
        except Exception as e:
            self.error = "Whiteboard connection failed. Close it and retry."
            self.note("DC error " + repr(e))

    def receive(self, data):
        try:
            message = json.loads(data)
            if isinstance(message, dict) and "room" in message:
                shared_board.receive(self, message)
            else:
                self.record(message)
            self.received += 1
        except (ValueError, TypeError):
            self.note("Invalid sketch message")

    def record(self, item):
        if item == {"clear": True}:
            self.board.clear()
        elif (
            isinstance(item, dict)
            and isinstance(item.get("pointList"), list)
            and len(item["pointList"]) <= 512
        ):
            self.board.append(item)
        else:
            raise ValueError()

    async def reset(self):
        await self.lines.leaving(self)
        self.stop_setup()
        await self.live.close()
        self.live = live.Live()
        if self.ims:
            self.ims.timer_stop()
        if self.change_timer:
            self.change_timer.cancel()
        self.discard_change()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.tasks = []
        await self.stop_channels(0)
        await self.stop_video()
        if getattr(self, "audio", None):
            self.audio.socket.close()
        self.party = ""
        self.video = None
        self.peer_video = None
        self.init_channels()
        self.events = dtmf.Events()
        self.state = "Idle"
        self.bdc = "Off"
        self.application = None
        self.call = ""
        await self.lines.released(self)

    def select_call(self, data):
        if self.state != "Idle":
            raise web.HTTPConflict(text="UE is busy")
        if not isinstance(data, dict):
            raise web.HTTPBadRequest()
        mode = data.get("mode", "whiteboard")
        self.initial = {
            "audio": 0,
            "bootstrap": 1,
            "whiteboard": 2,
            "video": 0,
            "video-bootstrap": 1,
            "video-whiteboard": 2,
        }.get(mode)
        self.with_video = mode in ("video", "video-bootstrap", "video-whiteboard")
        if self.initial is None:
            raise web.HTTPBadRequest(text="Unknown call type")
        default = (
            self.ims.default_number if self.ims else self.numbers[0 if side else 1]
        )
        number = data.get("destination", default)
        if not isinstance(number, str) or not re.fullmatch(r"\+?[0-9]{1,32}", number):
            raise web.HTTPBadRequest(text="Enter a number with optional leading +")
        if number == (self.ims.number if self.ims else self.numbers[side]):
            raise web.HTTPBadRequest(text="Choose another subscriber")
        if self.ims:
            self.ims.target = f"sip:{number}@{self.ims.domain}"
            self.party = number
        else:
            if number not in self.numbers:
                raise web.HTTPNotFound(text="Unknown direct subscriber")
            index = self.numbers.index(number)
            try:
                self.select_direct(index, self.direct_address(index))
            except OSError:
                raise web.HTTPServiceUnavailable(text="Peer DNS unavailable")

    async def action(self, cmd, data):
        if cmd == "dtmf":
            if self.state != "Connected" or self.events.pt is None:
                raise web.HTTPConflict(text="No active RFC 4733 session")
            if not isinstance(data, dict):
                raise web.HTTPBadRequest()
            if data.get("call_id", self.call) != self.call:
                raise web.HTTPConflict(text="Call changed")
            try:
                self.events.enqueue(data.get("digits"))
            except ValueError as exc:
                raise web.HTTPBadRequest(text=str(exc))
            return
        if cmd == "call":
            self.select_call(data)
        if cmd in ("upgrade", "downgrade"):
            try:
                await self.change(self.mode, video_on=cmd == "upgrade")
            except (ValueError, OSError) as exc:
                raise web.HTTPConflict(text=str(exc))
            return
        if cmd in ("enable", "launch", "close", "disable"):
            target = {"enable": 1, "launch": 2, "close": 1, "disable": 0}[cmd]
            if (
                self.mode
                not in {"enable": [0], "launch": [1], "close": [2], "disable": [1, 2]}[
                    cmd
                ]
            ):
                raise web.HTTPConflict(text="Invalid DC transition")
            try:
                await self.change(target)
            except (ValueError, OSError) as exc:
                raise web.HTTPConflict(text=str(exc))
            return
        if self.ims and cmd not in ("draw", "reset"):
            if not await self.ims.action(cmd):
                raise web.HTTPConflict(text="Check registration and call state")
            return
        if cmd == "call" and self.state == "Idle":
            await self.prepare(True)
            self.call = secrets.token_hex(12)
            self.state = "Calling"
            self.send("INVITE", body=self.sdp)
            self.arm_setup()
        elif cmd == "answer" and self.state == "Incoming":
            self.state = "Answering"
            self.send("200 OK", self.invite, self.sdp)
        elif cmd == "reject" and self.state == "Incoming":
            self.send("486 Busy Here", self.invite)
            await self.reset()
        elif cmd == "end" and self.state == "Connected":
            self.send("BYE")
            await self.reset()
        elif (
            cmd == "draw"
            and self.application
            and self.dc
            and self.dc.readyState == "open"
        ):
            self.record(data)
            self.dc.send(json.dumps(data).encode())
            self.sent += 1
        elif cmd == "reset":
            await self.reset()
        else:
            raise web.HTTPConflict(text="Action unavailable in current state")

    def status(self):
        return dict(
            dtmf=dict(
                payload=self.events.pt,
                keys=self.events.keys,
                received=self.events.received,
                pending=len(self.events.queue),
            ),
            network=(
                self.ims.status()
                if self.ims
                else {"mode": "direct", "subscriber": self.numbers[side]}
            ),
            bdc=self.bdc,
            video=self.video.status() if self.video else None,
            call_id=self.call,
            live=self.live.status(),
            rtp_ssrc=getattr(self, "ssrc", None) if self.state == "Connected" else None,
            dc_mode=self.mode,
            dc_pending=bool(self.pending_change),
            video_pending=bool(
                self.pending_change and self.pending_change["video_on"] is not None
            ),
            dc_error=self.error,
            dc_supported=self.supported,
            offered=(
                level(self.sdp) if self.state in ("Incoming", "Calling") else self.mode
            ),
            id=me,
            party=self.party if self.state != "Idle" else "",
            state=self.state,
            ip=self.ip,
            tx=self.tx,
            rx=self.rx,
            dtls=self.dtls.state if self.dtls else "off",
            dc=self.dc.readyState if self.dc else "closed",
            sent=self.sent,
            received=self.received,
            board=list(self.board),
            log=list(self.log),
        )


ue = UE()


async def presentation(r):
    target = r.match_info["target"]
    if target not in ids or (side and target != me):
        raise web.HTTPNotFound()
    return await screen.handle(r, ue.lines, control(target) if target != me else None)


async def media(r):
    target = r.match_info["target"]
    call = r.query.get("call", "")
    if not call or len(call) > 256:
        raise web.HTTPBadRequest()
    if target in ids and target != me and not side:
        from urllib.parse import quote

        return await live.proxy(
            r, f"ws://{control(target)}/media/{target}?call={quote(call,safe='')}"
        )
    leg = ue.lines.focus
    if (
        target != me
        or leg.state != "Connected"
        or leg.call != call
        or leg.held
        or leg.remote_held
    ):
        raise web.HTTPConflict(text="No matching call")
    return await leg.live.connect(r, lambda: leg.video is not None)


async def api(r):
    target, cmd = r.match_info["target"], r.match_info["cmd"]
    if r.method == "POST" and r.content_type != "application/json":
        raise web.HTTPUnsupportedMediaType()
    if target in ids and target != me and not side:
        async with r.app["client"].request(
            r.method,
            f"http://{control(target)}/api/{target}/{cmd}",
            data=await r.read(),
            timeout=3 if cmd == "status" else 30,
            headers={"Content-Type": "application/json"},
        ) as res:
            return web.Response(
                body=await res.read(), status=res.status, content_type=res.content_type
            )
    if target != me:
        raise web.HTTPNotFound()
    leg = ue.lines.focus
    if r.method == "GET" and cmd == "frame":
        frame = None
        if leg.video:
            frame = leg.video.gallery if ue.lines.bridge else leg.video.preview
        if not frame:
            raise web.HTTPNotFound()
        return web.Response(
            body=frame,
            content_type="image/jpeg",
            headers={"Cache-Control": "no-store"},
        )
    if r.method == "GET" and cmd == "script":
        if not leg.application:
            raise web.HTTPNotFound()
        return web.Response(
            body=leg.application,
            content_type="text/javascript",
            headers={"Cache-Control": "no-store"},
        )
    if r.method == "GET" and cmd == "status":
        return web.json_response(ue.lines.status())
    if r.method != "POST":
        raise web.HTTPBadRequest()
    async with ue.lock:
        payload = await r.json()
        if changing:
            raise web.HTTPConflict()
        await ue.lines.command(cmd, payload)
    return web.json_response({"ok": True})


async def life(app):
    await ue.init()
    async with ClientSession() as client:
        app["client"] = client
        yield
        await shutdown(ue)


async def shutdown(ue):
    ue.lines.closing = True
    await ue.lines.detach()
    for extra in ue.lines.slots[1:]:
        if extra.state == "Connected":
            await extra.action("end", {})
        await extra.reset()
    if ue.ims:
        if ue.state == "Connected":
            await ue.ims.action("end")
        if ue.ims.state == "Registered":
            ue.ims.register(True)
            for _ in range(20):
                if not ue.ims.pending:
                    break
                await asyncio.sleep(0.05)
        ue.ims.cancel_reg()
    ue.listener.cancel()
    await ue.reset()
    ue.sig.socket.close()


changing = False


async def replace():
    global ue
    candidate = UE()
    old = ue
    await shutdown(old)
    await asyncio.sleep(0)
    try:
        await candidate.init()
    except Exception:
        if hasattr(candidate, "listener"):
            await shutdown(candidate)
        await old.init()
        raise
    ue = candidate


async def profile(r):
    global changing
    if r.method == "GET":
        return web.json_response(
            settings.public(settings.load()),
            headers={
                "Cache-Control": "no-store",
                "X-UE-Managed": str(settings.managed).lower(),
            },
        )
    if settings.managed:
        raise web.HTTPForbidden(text="Configuration is externally managed")
    if r.content_type != "application/json" or r.headers.get("X-Lab") != "settings":
        raise web.HTTPForbidden()
    async with ue.lock:
        if changing or ue.lines.focus.state != "Idle":
            raise web.HTTPConflict(text="End both calls before applying settings.")
        changing = True
    try:
        if side:
            await replace()
        else:
            saved = settings.path.exists()
            old = settings.load()
            try:
                data = await r.json()
                new = settings.parse(data, old)
            except (KeyError, TypeError, ValueError) as exc:
                raise web.HTTPBadRequest(text=str(exc))
            async with r.app["client"].get(
                f"http://{peer}:{web_base+1}/api/{other}/status", timeout=3
            ) as status:
                if (await status.json())["state"] != "Idle":
                    raise web.HTTPConflict(text="End the call on UE-B first.")
            settings.save(new)
            applied = False
            try:
                await replace()
                applied = True
                async with r.app["client"].post(
                    f"http://{peer}:{web_base+1}/reload",
                    json={},
                    headers={"X-Lab": "settings"},
                    timeout=15,
                ) as result:
                    if result.status == 409:
                        raise web.HTTPConflict(text="UE-B is busy. End its call first.")
                    if result.status != 200:
                        raise web.HTTPBadRequest(
                            text="Check UE-B password, bind address and ports."
                        )
            except Exception:
                if saved:
                    settings.save(old)
                else:
                    settings.path.unlink()
                if applied:
                    await replace()
                raise
        return web.json_response({"ok": True})
    except web.HTTPException:
        raise
    except Exception:
        raise web.HTTPBadRequest(
            text="Apply failed. Check proxy DNS, passwords, local addresses, ports and peer availability."
        )
    finally:
        changing = False


app = web.Application(client_max_size=32768)
app.middlewares.append(dashboard.access_policy())
app.cleanup_ctx.append(life)
if side:
    app.router.add_post("/reload", profile)
else:

    async def directory(request):
        return web.json_response(ids, headers={"Cache-Control": "no-store"})

    app.router.add_get("/ues", directory)
    app.router.add_get("/settings", profile)
    app.router.add_post("/settings", profile)
app.router.add_route("*", "/api/{target:100[0-9][0-9]}/{cmd:[a-z]+}", api)


async def assets(r):
    return web.FileResponse(ROOT / ("index.html" if r.path == "/" else "sample.js"))


app.router.add_get("/media/{target:100[0-9][0-9]}", media)
app.router.add_get("/media/{target:100[0-9][0-9]}/{action:present|watch}", presentation)
app.router.add_get("/screen.js", lambda r: web.FileResponse(ROOT / "screen.js"))
app.router.add_get("/live.js", lambda r: web.FileResponse(ROOT / "live.js"))
app.router.add_get(
    "/audio-worklet.js", lambda r: web.FileResponse(ROOT / "audio-worklet.js")
)
app.router.add_get("/", assets)

if __name__ == "__main__":
    bind = os.getenv("BIND", "127.0.0.1")
    if not side:
        bind = os.getenv("DASHBOARD_BIND", bind)
    web.run_app(
        app,
        host=bind,
        port=port,
        access_log=None,
        ssl_context=None if side else dashboard.tls_context(),
    )
