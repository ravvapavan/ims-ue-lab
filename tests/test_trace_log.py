import unittest
from unittest.mock import patch

import trace_log


class TraceTests(unittest.TestCase):
    def test_redaction(self):
        for name in ("Authorization", "PROXY-authorization", "WWW-Authenticate",
                     "Proxy-Authenticate", "Authentication-Info", "Proxy-Authentication-Info"):
            msg = trace_log.redact(f"TX  INVITE\r\n{name} : Digest secret\r\n\tnonce=secret\r\n\r\nm=audio 5062\r\na=ice-pwd:secret")
            self.assertNotIn("secret", msg)
            self.assertIn("m=audio 5062", msg)

    @patch("builtins.print")
    def test_direction_and_disable(self, output):
        args = (("127.0.0.1", 5070), ("192.0.2.1", 5060))
        with patch.object(trace_log, "enabled", True):
            trace_log.emit(1, 0, "ims", "RX  SIP/2.0 200 OK", *args)
        output.assert_called_once_with(
            "UE-B ims slot=1 UDP 192.0.2.1:5060 -> 127.0.0.1:5070 RX  SIP/2.0 200 OK",
            flush=True,
        )
        with patch.object(trace_log, "enabled", False):
            trace_log.emit(1, 0, "ims", "TX  REGISTER", *args)
        self.assertEqual(output.call_count, 1)
