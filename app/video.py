"""Bidirectional H.264 test media and multi-party composition."""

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


def tile(frame, columns):
    width, height = (240, 134) if columns == 2 else (160, 90)
    small = frame.reformat(width=width, height=height, format="rgba")
    plane = small.planes[0]
    pixels = memoryview(plane)
    return tuple(
        bytes(pixels[i : i + width * 4])
        for i in range(0, height * plane.line_size, plane.line_size)
    )


def mosaic(*pictures):
    columns = 2 if len(pictures) <= 4 else 3
    width, height = (240, 134) if columns == 2 else (160, 90)
    top = (270 - height * ((len(pictures) + columns - 1) // columns)) // 2
    canvas = bytearray(480 * 270 * 4)
    for index, rows in enumerate(pictures):
        if not rows or len(rows) != height:
            continue
        y, x = divmod(index, columns)
        for row, pixels in enumerate(rows):
            start = ((top + y * height + row) * 480 + x * width) * 4
            canvas[start : start + len(pixels)] = pixels
    result = av.VideoFrame(480, 270, "rgba")
    result.planes[0].update(canvas)
    return result.reformat(format="yuv420p")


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
        self.layout = None
        self.encoder = H264Encoder()
        self.encoder.target_bitrate = 600000

    def encode(self, rgba=None, layout=None, peer=None):
        frame = self.sink.pull()
        if rgba is not None:
            camera = av.VideoFrame(480, 270, "rgba")
            camera.planes[0].update(rgba)
            camera = camera.reformat(format="yuv420p")
            camera.pts = frame.pts
            camera.time_base = frame.time_base
            frame = camera
        if layout:
            combined = mosaic(tile(frame, layout[3]), *peer)
            combined.pts, combined.time_base = frame.pts, frame.time_base
            frame = combined
        changed = self.layout is not layout
        self.layout = layout
        return self.encoder.encode(
            frame, force_keyframe=changed or frame.pts % FPS == 0
        )


class Receiver:
    def __init__(self):
        self.decoder = av.CodecContext.create("h264", "r")
        self.decoder.thread_count = 1
        self.jpeg = None

    def decode(self, unit, joined=False):
        frames = self.decoder.decode(av.Packet(unit))
        if not frames:
            return None
        frame = frames[-1]
        if frame.width > 1280 or frame.height > 720:
            raise ValueError("Unexpected resolution")
        return tile(frame, joined) if joined else None, self.preview(frame)

    def preview(self, frame):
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
        self.paused = False
        self.peer_ssrc = None
        self.tx = self.rx = self.frames = self.gaps = self.errors = 0
        self.preview = None
        self.failure = ""
        self.layout = self.picture = self.gallery = None

    def join(self, host, peer, primary):
        self.layout = (
            host,
            peer,
            Receiver() if primary else None,
            2 if len(peer) < 4 else 3,
        )

    def leave(self):
        self.layout = self.picture = self.gallery = None

    def compose(self, source, rgba, layout, own, peer):
        # The guest gets the host and the opposite guest, never its own image.
        encoded = source.encode(rgba, layout, peer)
        gallery = None
        if layout and layout[2]:
            gallery = layout[2].preview(mosaic(own, *peer))
        return encoded, gallery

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
            if self.paused:
                await asyncio.sleep(0.05)
                deadline = loop.time()
                continue
            layout = self.layout
            live = layout[0] if layout else self.live
            peer = [v.picture for v in layout[1]] if layout else None
            (payloads, timestamp), gallery = await asyncio.to_thread(
                self.compose, source, live.frame(), layout, self.picture, peer
            )
            if self.paused or layout is not self.layout:
                continue
            self.gallery = gallery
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
            if self.paused:
                continue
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
                    layout = self.layout
                    preview = await asyncio.to_thread(
                        decoder.decode, bytes(unit), layout[3] if layout else 0
                    )
                    unit.clear()
                    if preview:
                        picture, self.preview = preview
                        if layout and layout is self.layout:
                            self.picture = picture
                        self.frames += 1
            except (ValueError, IndexError, av.error.FFmpegError) as exc:
                damaged = True
                self.errors += 1
                if self.errors <= 3:
                    self.note("Video decode error " + repr(exc))
