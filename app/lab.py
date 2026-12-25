"""Two fixed lab peers. Direct SIP/UDP, PCMA silence, SCTP over DTLS."""

import asyncio, json, os, re, secrets, socket, struct, time
from collections import deque
from pathlib import Path
import video, live
from channels import Channels, level
from ims import endpoint
import settings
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
me, other = str(10001 + side), str(10002 - side)
local = os.getenv("LOCAL", "127.0.0.1")
peer = os.getenv("PEER", "127.0.0.1")
base, remote = (5060, 5070)[side], (5070, 5060)[side]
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
        self.live = live.Live()
        self.ims = config(side) if __name__ == "__main__" else None
        self.video = None
        self.peer_video = None
        self.init_channels()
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

    def note(self, msg):
        msg = re.sub(r"\r\n[ \t]+", " ", msg)
        msg = re.sub(
            r"(?im)^((?:proxy-)?authorization|www-authenticate|proxy-authenticate|authentication-info):[^\n]*",
            r"\1: [redacted]",
            msg,
        )
        self.log.appendleft(time.strftime("%H:%M:%S ") + msg)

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
                lambda: Wire(role),
                local_addr=(self.ip, base + offset),
                remote_addr=(self.dest, remote + offset),
            )
        )[1]

    async def init(self):
        if self.ims:
            self.ip = socket.gethostbyname(self.ims.account.get("local_ip") or local)
            self.ims.bind(self)
            self.sig = await self.wire(0)
            self.listener = asyncio.create_task(self.listen())
            if self.ims.cfg["auto_register"]:
                self.ims.register()
            return
        self.ip, self.dest = socket.gethostbyname(local), socket.gethostbyname(peer)
        self.uri = f"sip:{me}@{self.ip}:{base}"
        self.target = f"sip:{other}@{self.dest}:{remote}"
        self.sig = await self.wire(0)
        self.listener = asyncio.create_task(self.listen())
        self.note("Direct SIP ready on " + self.uri)

    async def prepare(self, caller, body=""):
        self.init_channels()
        self.ssrc = None
        self.caller = caller
        self.tag = secrets.token_hex(5)
        self.rtag = ""
        self.board.clear()
        self.tx = self.rx = self.sent = self.received = 0
        self.audio = await self.wire(2)
        addr = self.ims.ip if self.ims else self.ip
        audio_port = self.ims.ports[1] if self.ims else base + 2
        self.audio_sdp = f"v=0\r\no=- {secrets.randbits(48)} VERSION IN IP4 {addr}\r\ns=UE Lab\r\nc=IN IP4 {addr}\r\nt=0 0\r\nm=audio {audio_port} RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\na=ptime:20\r\na=sendrecv\r\n"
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

    def send(self, kind, req=None, body=""):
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
            fields["Max-Forwards"] = 70
        fields["Call-ID"] = self.call
        fields["Contact"] = f"<{self.uri}>"
        if body:
            fields["Content-Type"] = "application/sdp"
        fields["Content-Length"] = len(body.encode())
        packet = "\r\n".join(
            [start, *(f"{k}: {v}" for k, v in fields.items()), "", body]
        )
        self.sig.socket.sendto(packet.encode())
        self.note("TX  " + packet)

    async def listen(self):
        while True:
            data = await self.sig._recv()
            try:
                async with self.lock:
                    if changing and data.startswith(b"INVITE "):
                        continue
                    packet = data.decode()
                    if self.ims:
                        self.note("RX  " + packet)
                        await self.ims.incoming(packet)
                        continue
                    head, body = packet.split("\r\n\r\n", 1)
                    line, *rows = head.split("\r\n")
                    h = dict(row.split(": ", 1) for row in rows)
                    self.note("RX  " + packet)
                    if await self.midcall(line, h, body):
                        continue
                    if line.startswith("INVITE ") and self.state == "Idle":
                        try:
                            await self.prepare(False, body)
                        except (ValueError, OSError):
                            self.call = h["Call-ID"]
                            self.send("488 Not Acceptable Here", h)
                            self.call = ""
                            continue
                        self.call, self.invite, self.answer = h["Call-ID"], h, body
                        self.rtag = h["From"].split(";tag=")[1]
                        self.state = "Incoming"
                        self.send("180 Ringing", h)
                    elif h["Call-ID"] == self.call:
                        if (
                            line.startswith("SIP/2.0 200")
                            and self.state == "Calling"
                            and h["CSeq"].endswith("INVITE")
                        ):
                            self.rtag = h["To"].split(";tag=")[1]
                            self.send("ACK")
                            self.start(body)
                        elif line.startswith("ACK ") and self.state == "Answering":
                            self.start(self.answer)
                        elif line.startswith("BYE "):
                            self.send("200 OK", h)
                            await self.reset()
                        elif line.startswith("SIP/2.0 486"):
                            self.send("ACK")
                            await self.reset()
            except Exception as e:
                self.note("Signalling error " + repr(e))

    def start(self, body):
        self.state = "Connected"
        self.peer_audio = endpoint(body, "audio")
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

    async def allocate_video(self):
        return video.Video(await self.wire(6), side, self.note, self.live)

    def start_video(self, destination):
        if not destination:
            raise ValueError("Video declined")
        self.peer_video = destination
        if self.ims:
            self.video.wire.destination = destination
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
            header = struct.pack("!BBHII", 128, 8, seq, stamp, ssrc)
            await self.audio._send(header + self.live.sample())
            self.tx += 1
            seq, stamp = (seq + 1) % 65536, (stamp + 160) % 4294967296
            await asyncio.sleep(0.02)

    async def read_audio(self):
        while True:
            data = await self.audio._recv()
            if len(data) == 172 and data[:2] == b"\x80\x08":
                self.rx += 1
                self.live.receive_audio(data[12:])

    async def connect(self, body):
        try:
            for expected in (
                []
                if self.ims
                else [
                    f"c=IN IP4 {self.dest}",
                    f"m=application {remote+4} ",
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
            self.record(json.loads(data))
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
        self.video = None
        self.peer_video = None
        self.init_channels()
        self.state = "Idle"
        self.bdc = "Off"
        self.application = None
        self.call = ""

    async def action(self, cmd, data):
        if cmd == "call":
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
            network=(
                self.ims.status() if self.ims else {"mode": "direct", "subscriber": me}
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


async def media(r):
    if r.headers.get("Origin") != f"{r.scheme}://{r.host}":
        raise web.HTTPForbidden()
    target = r.match_info["target"]
    call = r.query.get("call", "")
    if not call or len(call) > 256:
        raise web.HTTPBadRequest()
    if target == other and not side:
        from urllib.parse import quote

        return await live.proxy(
            r, f"ws://{peer}:{web_base+1}/media/{target}?call={quote(call,safe='')}"
        )
    if target != me or ue.state != "Connected" or ue.call != call:
        raise web.HTTPConflict(text="No matching call")
    return await ue.live.connect(r, lambda: ue.video is not None)


async def api(r):
    target, cmd = r.match_info["target"], r.match_info["cmd"]
    if r.method == "POST" and r.content_type != "application/json":
        raise web.HTTPUnsupportedMediaType()
    if target == other and not side:
        async with r.app["client"].request(
            r.method,
            f"http://{peer}:{web_base+1}/api/{other}/{cmd}",
            data=await r.read(),
            headers={"Content-Type": "application/json"},
        ) as res:
            return web.Response(
                body=await res.read(), status=res.status, content_type=res.content_type
            )
    if target != me:
        raise web.HTTPNotFound()
    if r.method == "GET" and cmd == "frame":
        if not ue.video or not ue.video.preview:
            raise web.HTTPNotFound()
        return web.Response(
            body=ue.video.preview,
            content_type="image/jpeg",
            headers={"Cache-Control": "no-store"},
        )
    if r.method == "GET" and cmd == "script":
        if not ue.application:
            raise web.HTTPNotFound()
        return web.Response(
            body=ue.application,
            content_type="text/javascript",
            headers={"Cache-Control": "no-store"},
        )
    if r.method == "GET" and cmd == "status":
        return web.json_response(ue.status())
    if r.method != "POST":
        raise web.HTTPBadRequest()
    async with ue.lock:
        payload = await r.json()
        if changing:
            raise web.HTTPConflict()
        await ue.action(cmd, payload)
    return web.json_response({"ok": True})


async def life(app):
    await ue.init()
    async with ClientSession() as client:
        app["client"] = client
        yield
        await shutdown(ue)


async def shutdown(ue):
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
    if (
        r.content_type != "application/json"
        or r.headers.get("X-Lab") != "settings"
        or r.headers.get("Origin", r.scheme + "://" + r.host)
        != r.scheme + "://" + r.host
    ):
        raise web.HTTPForbidden()
    async with ue.lock:
        if changing or ue.state != "Idle":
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
app.cleanup_ctx.append(life)
if side:
    app.router.add_post("/reload", profile)
else:
    app.router.add_get("/settings", profile)
    app.router.add_post("/settings", profile)
app.router.add_route("*", "/api/{target:1000[12]}/{cmd:[a-z]+}", api)


async def assets(r):
    return web.FileResponse(ROOT / ("index.html" if r.path == "/" else "sample.js"))


app.router.add_get("/media/{target:1000[12]}", media)
app.router.add_get("/live.js", lambda r: web.FileResponse(ROOT / "live.js"))
app.router.add_get(
    "/audio-worklet.js", lambda r: web.FileResponse(ROOT / "audio-worklet.js")
)
app.router.add_get("/", assets)

if __name__ == "__main__":
    web.run_app(app, host=os.getenv("BIND", "127.0.0.1"), port=port, access_log=None)
