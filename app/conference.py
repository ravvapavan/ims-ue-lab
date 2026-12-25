"""Local multi-party PCMA bridge. The foreground RTP clock drives all mixes."""

from collections import deque
import secrets

SILENCE = b"\xd5" * 160


def decode(code):
    a = code ^ 0x55
    exp = (a >> 4) & 7
    mag = (16 * (a & 15) + 8 + (256 if exp else 0)) << max(0, exp - 1)
    return mag if a & 128 else -mag


def encode(sample):
    mag = sample if sample >= 0 else -1 - sample
    exp = max(0, mag.bit_length() - 8)
    return ((exp << 4) | ((mag >> max(4, exp + 3)) & 15)) ^ (
        0xD5 if sample >= 0 else 0x55
    )


# Average in linear PCM, leaving headroom for two simultaneous full-scale voices.
PCM = tuple(map(decode, range(256)))
PAIR = tuple(bytes(encode((x + y) // 2) for y in PCM) for x in PCM)


def mix(first, second):
    return bytes(PAIR[a][b] for a, b in zip(first, second))


class Conference:
    def __init__(self, current, resumed):
        self.id = secrets.token_hex(10)
        self.current = current
        self.resumed = resumed
        self.operation = None
        self.media_error = ""
        self.screen = None
        self.sharing = None
        self.board_error = ""
        self.legs = [current, resumed]
        self.sync_video()
        self.frames = 0
        self.muted = set()
        self.inputs = {leg: deque(maxlen=4) for leg in (current, resumed)}
        self.out = {resumed: deque(maxlen=3)}
        self.members = {"host": None, current.call: current, resumed.call: resumed}
        for leg in self.inputs:
            leg.events.queue.clear()
            leg.events.tick = 0
        current.live.mic.clear()

    def add(self, leg):
        self.legs.append(leg)
        self.members[leg.call] = leg
        self.inputs[leg] = deque(maxlen=4)
        self.out[leg] = deque(maxlen=3)
        self.sync_video()
        if self.sharing:
            self.sharing.extend(leg)

    def remove(self, leg):
        if self.screen:
            self.screen.remove(self, leg.call)
        if self.sharing:
            self.sharing.drop(leg)
        self.legs.remove(leg)
        self.members.pop(leg.call)
        self.muted.discard(leg.call)
        self.inputs.pop(leg)
        self.current, self.resumed = self.legs[:2]
        self.out = {d: deque(maxlen=3) for d in self.legs[1:]}
        self.sync_video()

    def disconnect_video(self):
        for leg in self.legs:
            if leg.video:
                leg.video.leave()
                leg.video.paused = leg.held or leg.remote_held

    def sync_video(self):
        if all(d.video for d in self.legs):
            self.kind = "video"
            for leg in self.legs:
                peers = [d.video for d in self.legs if d is not leg]
                leg.video.join(self.current.live, peers, leg is self.current)
                leg.video.paused = False
        else:
            self.kind = "audio"
            for leg in self.legs:
                if leg.video:
                    leg.video.paused = True
                    leg.video.leave()

    async def change_media(self, enabled):
        self.original_video = self.kind == "video"
        self.operation = "upgrade" if enabled else "downgrade"
        self.media_error = ""
        await self.advance()

    async def advance(self, error=""):
        """Continue under the shared SIP lock after each video answer."""
        if error:
            if self.operation == "rollback":
                self.media_error += " Rollback failed. Video paused. Retry either mode."
                self.operation = None
                return
            self.media_error = error
            self.operation = "rollback"
        enabled = (
            self.original_video
            if self.operation == "rollback"
            else self.operation == "upgrade"
        )
        leg = next((d for d in reversed(self.legs) if bool(d.video) != enabled), None)
        if leg is None:
            self.operation = None
            return
        try:
            await leg.change(leg.mode, video_on=enabled, conference=self.operation)
            return
        except (ValueError, OSError) as exc:
            leg.discard_change()
            await self.advance(str(exc) or "Video unavailable")
            return

    def status(self, number):
        return dict(
            id=self.id,
            kind=self.kind,
            screen=self.screen.status() if self.screen else None,
            whiteboard=(
                ("open" if self.sharing.active else "opening")
                if self.sharing
                else "off"
            ),
            board_error=self.board_error,
            media_error=self.media_error,
            partial=any(bool(d.video) != bool(self.current.video) for d in self.legs),
            frames=self.frames,
            members=[
                dict(
                    id=key, number=leg.party if leg else number, muted=key in self.muted
                )
                for key, leg in self.members.items()
            ],
        )

    def mute(self, key, muted):
        leg = self.members[key]
        if muted:
            self.muted.add(key)
        else:
            self.muted.discard(key)
        if leg:
            self.inputs[leg].clear()
        else:
            self.current.live.mic.clear()
        for q in self.out.values():
            q.clear()

    def receive(self, leg, frame):
        if leg.call not in self.muted:
            self.inputs[leg].append(frame)

    def sample(self, leg):
        if leg is not self.current:
            q = self.out[leg]
            return q.popleft() if q else SILENCE
        mic = self.current.live.sample()
        if "host" in self.muted:
            mic = SILENCE
        sources = [mic] + [q.popleft() if q else SILENCE for q in self.inputs.values()]
        # Compute a linear PCM sum once, then subtract each listener's input.
        n = len(self.legs)
        linear = [tuple(map(PCM.__getitem__, frame)) for frame in sources]
        total = tuple(map(sum, zip(*linear)))

        def without(index):
            return bytes(encode((x - y) // n) for x, y in zip(total, linear[index]))

        self.current.live.receive_audio(without(0))
        for i, d in enumerate(self.legs[1:], 2):
            self.out[d].append(without(i))
        self.frames += 1
        return without(1)
