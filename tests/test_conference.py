"""Codec and conference audio isolation checks without Docker."""

import unittest

from conference import Conference, SILENCE, decode, encode, mix
from live import Live


class Leg:
    video = None

    def __init__(self, call):
        self.call = self.party = call
        self.live = Live()
        self.events = type("Events", (), {"queue": [], "tick": 0})()


class ConferenceTests(unittest.TestCase):
    def test_alaw_codes(self):
        self.assertEqual(
            [decode(x) for x in (0xD5, 0x55, 0xAA, 0x2A)], [8, -8, 32256, -32256]
        )
        for code in range(256):
            self.assertEqual(encode(decode(code)), code)

    def test_linear_headroom(self):
        peak = b"\xaa" * 160
        self.assertEqual(mix(peak, peak), peak)
        self.assertEqual(mix(peak, b"\x2a" * 160), SILENCE)
        self.assertEqual(mix(SILENCE, SILENCE), SILENCE)

    def test_muting_discards_queued_audio(self):
        a, b = Leg("a"), Leg("b")
        bridge = Conference(a, b)
        voice = b"\x95" * 160
        for _ in range(20):
            bridge.receive(a, voice)
        self.assertEqual(len(bridge.inputs[a]), 4)
        bridge.sample(a)
        bridge.mute("a", True)
        self.assertEqual(bridge.sample(b), SILENCE)
        bridge.receive(a, voice)
        bridge.mute("a", False)
        self.assertEqual(bridge.sample(a), SILENCE)
        self.assertEqual(bridge.sample(b), SILENCE)
        a.live.mic.append(voice)
        bridge.mute("host", True)
        bridge.sample(a)
        self.assertEqual(bridge.sample(b), SILENCE)


class ConferenceUpdateTests(unittest.IsolatedAsyncioTestCase):
    async def test_downgrade_failure_restores_first_leg(self):
        from unittest.mock import AsyncMock, Mock

        a, b = Leg("a"), Leg("b")
        for leg in (a, b):
            leg.video = Mock()
            leg.change = AsyncMock()
            leg.mode = 0
        bridge = Conference(a, b)
        bridge.mute("host", True)
        await bridge.change_media(False)
        b.change.assert_awaited_once_with(0, video_on=False, conference="downgrade")
        b.video = None
        bridge.sync_video()
        self.assertTrue(a.video.paused)
        await bridge.advance()
        a.change.assert_awaited_once_with(0, video_on=False, conference="downgrade")
        await bridge.advance("Media negotiation timed out")
        b.change.assert_awaited_with(0, video_on=True, conference="rollback")
        b.video = Mock()
        bridge.sync_video()
        await bridge.advance()
        self.assertIsNone(bridge.operation)
        self.assertEqual(bridge.kind, "video")
        self.assertFalse(a.video.paused or b.video.paused)
        self.assertEqual(bridge.muted, {"host"})
        self.assertIn("timed out", bridge.media_error)

    async def test_failed_rollback_keeps_mixer_and_allows_retry(self):
        from unittest.mock import AsyncMock, Mock

        a, b = Leg("a"), Leg("b")
        for leg in (a, b):
            leg.change = AsyncMock()
            leg.mode = 0
        bridge = Conference(a, b)
        await bridge.change_media(True)
        b.video = Mock()
        bridge.sync_video()
        a.discard_change = Mock()
        a.change.side_effect = OSError("port unavailable")
        await bridge.advance()
        a.discard_change.assert_called_once()
        await bridge.advance("rollback refused")
        self.assertIsNone(bridge.operation)
        self.assertTrue(b.video.paused)
        self.assertIn("Rollback failed", bridge.media_error)
        self.assertTrue(bridge.status("host")["partial"])
        bridge.sample(a)
        self.assertEqual(bridge.frames, 1)
        await bridge.change_media(False)
        b.change.assert_awaited_with(0, video_on=False, conference="downgrade")
        b.video = None
        bridge.sync_video()
        await bridge.advance()
        self.assertFalse(bridge.status("host")["partial"])
        self.assertEqual(bridge.media_error, "")


class MultiPartyTests(unittest.TestCase):
    def test_every_listener_excludes_self(self):
        for count in range(3, 9):
            guests = [Leg(str(n)) for n in range(1, count)]
            bridge = Conference(*guests[:2])
            for leg in guests[2:]:
                bridge.add(leg)
            live = guests[0].live
            live.listening = True
            for source in range(count):
                inputs = [
                    b"\xaa" * 160 if n == source else SILENCE for n in range(count)
                ]
                live.mic.append(inputs[0])
                for leg, frame in zip(guests, inputs[1:]):
                    bridge.receive(leg, frame)
                outputs = [bridge.sample(leg) for leg in guests]
                outputs.insert(0, live.playback.get_nowait())
                for n, out in enumerate(outputs):
                    self.assertEqual(len(out), 160)
                    self.assertEqual(out == SILENCE, n == source, (count, n, source))
