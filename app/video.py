"""Bidirectional H.264 test media for the fixed two-UE lab."""

import asyncio
from fractions import Fraction
import re
import secrets
import struct
import av
from aiortc.codecs.h264 import H264Encoder, h264_depayload
from aiortc.rtp import RtpPacket
from ims import endpoint

FPS = 15
PT = 96


def destination(body):
    addr = endpoint(body, "video")
    if not addr:
        return None
    section = re.split(r"(?m)^m=", body.split("m=video ", 1)[1])[0]
    if (
        not re.match(r"\d+ RTP/AVP [^\r\n]*\b96\b", section)
        or not re.search(r"(?im)^a=rtpmap:96 H264/90000\s*$", section)
        or not re.search(r"(?im)^a=fmtp:96 [^\r\n]*\bpacketization-mode=1\b", section)
        or re.search(r"(?m)^a=(inactive|sendonly|recvonly)", section)
    ):
        raise ValueError("Expected sendrecv H.264 PT 96, packetization mode 1")
    return addr


def description(port):
    return (
        f"m=video {port} RTP/AVP 96\r\n"
        "a=rtpmap:96 H264/90000\r\n"
        "a=fmtp:96 packetization-mode=1;profile-level-id=42e01f\r\n"
        "a=sendrecv\r\n"
    )


class Pattern:
    def __init__(self, mirror):
        self.graph = g = av.filter.Graph()
        source = g.add("testsrc2", f"size=480x270:rate={FPS}")
        if mirror:
            flip = g.add("hflip")
            source.link_to(flip)
            source = flip
        self.sink = g.add("buffersink")
        source.link_to(self.sink)
        g.configure()
        self.encoder = H264Encoder()
        self.encoder.target_bitrate = 600000

    def encode(self, rgba=None):
        frame = self.sink.pull()
        if rgba is not None:
            camera = av.VideoFrame(480, 270, "rgba")
            camera.planes[0].update(rgba)
            camera = camera.reformat(format="yuv420p")
            camera.pts = frame.pts
            camera.time_base = frame.time_base
            frame = camera
        return self.encoder.encode(frame, force_keyframe=frame.pts % FPS == 0)


class Receiver:
    def __init__(self):
        self.decoder = av.CodecContext.create("h264", "r")
        self.decoder.thread_count = 1
        self.jpeg = None

    def decode(self, unit):
        frames = self.decoder.decode(av.Packet(unit))
        if not frames:
            return None
        frame = frames[-1]
        if frame.width > 1280 or frame.height > 720:
            raise ValueError("Unexpected resolution")
        if not self.jpeg:
            self.jpeg = av.CodecContext.create("mjpeg", "w")
            self.jpeg.width = frame.width
            self.jpeg.height = frame.height
            self.jpeg.pix_fmt = "yuvj420p"
            self.jpeg.time_base = Fraction(1, FPS)
            self.jpeg.thread_count = 1
        return bytes(self.jpeg.encode(frame.reformat(format="yuvj420p"))[0])


class Video:
    def __init__(self, wire, side, note, live):
        self.live = live
        self.wire, self.side, self.note = wire, side, note
        self.ssrc = secrets.randbits(32)
        self.peer_ssrc = None
        self.tx = self.rx = self.frames = self.gaps = self.errors = 0
        self.preview = None
        self.failure = ""

    def status(self):
        return dict(
            tx=self.tx,
            rx=self.rx,
            frames=self.frames,
            ssrc=self.ssrc,
            peer_ssrc=self.peer_ssrc,
            gaps=self.gaps,
            errors=self.errors,
            failure=self.failure,
        )

    async def run(self, worker):
        try:
            await worker()
        except Exception as exc:
            self.failure = "Video " + worker.__name__ + " failed"
            self.note(self.failure + " " + repr(exc))

    async def send(self):
        source = Pattern(self.side)
        seq, origin = secrets.randbits(16), secrets.randbits(32)
        loop = asyncio.get_running_loop()
        deadline = loop.time()
        while True:
            payloads, timestamp = await asyncio.to_thread(
                source.encode, self.live.frame()
            )
            for i, payload in enumerate(payloads):
                marker = 128 if i == len(payloads) - 1 else 0
                header = struct.pack(
                    "!BBHII",
                    128,
                    marker | PT,
                    seq,
                    (timestamp + origin) & 0xFFFFFFFF,
                    self.ssrc,
                )
                await self.wire._send(header + payload)
                self.tx += 1
                seq = (seq + 1) & 0xFFFF
            deadline = max(loop.time(), deadline + 1 / FPS)
            await asyncio.sleep(max(0, deadline - loop.time()))

    async def receive(self):
        decoder = Receiver()
        seq = stamp = None
        unit = bytearray()
        damaged = False
        while True:
            data = await self.wire._recv()
            try:
                p = RtpPacket.parse(data)
                if p.payload_type != PT:
                    continue
                if self.peer_ssrc is None:
                    self.peer_ssrc = p.ssrc
                if self.peer_ssrc != p.ssrc:
                    continue
                self.rx += 1
                if p.timestamp != stamp:
                    stamp = p.timestamp
                    unit.clear()
                    damaged = False
                if seq is not None and p.sequence_number != seq:
                    self.gaps += 1
                    damaged = True
                seq = (p.sequence_number + 1) & 0xFFFF
                if damaged:
                    continue
                unit.extend(h264_depayload(p.payload))
                if len(unit) > 1024 * 1024:
                    raise ValueError("Frame too large")
                if p.marker:
                    preview = await asyncio.to_thread(decoder.decode, bytes(unit))
                    unit.clear()
                    if preview:
                        self.preview = preview
                        self.frames += 1
            except (ValueError, IndexError, av.error.FFmpegError) as exc:
                damaged = True
                self.errors += 1
                if self.errors <= 3:
                    self.note("Video decode error " + repr(exc))
