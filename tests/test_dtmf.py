import struct
import unittest
from dtmf import Events, KEYS, describe, negotiate

BASE = "m=audio 5062 RTP/AVP 8\r\na=ptime:20\r\n"


class TelephoneEvents(unittest.TestCase):
    def test_negotiation(self):
        self.assertEqual(negotiate(BASE), (None, ""))
        self.assertEqual(negotiate(describe(BASE, 112, "012*#")), (112, "012*#"))
        offer = describe(BASE, 101, KEYS)
        self.assertEqual(negotiate(offer), (101, KEYS))
        for wrong in (
            offer.replace("8000", "16000"),
            offer.replace("5062", "0"),
            offer.replace("8 101", "8"),
            offer.replace("audio", "video"),
        ):
            self.assertEqual(negotiate(wrong), (None, ""))

    def test_packet_train(self):
        tx, rx = Events(112, KEYS), Events(112, KEYS)
        tx.enqueue("##")
        packets = []
        for i in range(26):
            report = tx.packet((0xFFFFFF00 + i * 160) % 2**32)
            if report:
                pt, stamp, body = report
                packets.append(struct.pack("!BBHII", 128, pt, i, stamp, 1) + body)
        self.assertFalse(tx.queue)
        self.assertEqual(len(packets), 20)
        for train in (packets[:10], packets[10:]):
            self.assertEqual([p[1] for p in train], [240] + [112] * 9)
            self.assertEqual(len({p[4:8] for p in train}), 1)
            self.assertEqual(
                [int.from_bytes(p[-2:], "big") for p in train],
                list(range(160, 1281, 160)) + [1280] * 2,
            )
            self.assertEqual(
                [p[12:14] for p in train],
                [bytes([11, 10])] * 7 + [bytes([11, 138])] * 3,
            )
            for p in reversed(train[1:]):
                rx.receive(p)
        rx.receive(packets[0])
        self.assertEqual(rx.received, "##")

    def test_invalid_and_bounded(self):
        events = Events(101, "12")
        for value in (None, "", "0", "1" * 33, [], 42):
            with self.assertRaises(ValueError):
                events.enqueue(value)
        events.enqueue("1" * 32)
        events.enqueue("2" * 32)
        with self.assertRaises(ValueError):
            events.enqueue("1")
        for packet in (
            b"",
            bytes(16),
            bytes([128, 101]) + bytes(14),
            bytes([128, 102]) + bytes(13) + b"x",
        ):
            events.receive(packet)
        self.assertEqual(events.received, "")
