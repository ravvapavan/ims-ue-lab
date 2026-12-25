import unittest
from unittest.mock import patch
from ims import digest, endpoint, headers


class SIPTests(unittest.TestCase):
    def test_digest_vector(self):
        # Public RFC 2617 example for the legacy Digest algorithm.
        challenge = (
            'Digest realm="testrealm@host.com", qop="auth,auth-int", '
            'nonce="dcd98b7102dd2f0e8b11d0f600bfb0c093"'
        )
        with patch("ims.token", return_value="0a4f113b"):
            answer = digest(
                [challenge], "Mufasa", "Circle Of Life", "GET", "/dir/index.html", ""
            )
        self.assertIn('response="6629fae49393a05397450978507c4ef1"', answer)
        with self.assertRaises(ValueError):
            digest(
                [challenge], "user", "secret", "REGISTER", "sip:example.org", "other"
            )

    def test_per_media(self):
        body = "c=IN IP4 192.0.2.1\r\nm=audio 31000 RTP/AVP 8\r\nm=application 38000 UDP/DTLS/SCTP webrtc-datachannel\r\nc=IN IP4 192.0.2.2\r\n"
        self.assertEqual(endpoint(body, "audio"), ("192.0.2.1", 31000))
        self.assertEqual(endpoint(body, "application"), ("192.0.2.2", 38000))
        self.assertIsNone(endpoint(body.replace("38000", "0"), "application"))

    def test_repeat_headers(self):
        _, h, _ = headers("SIP/2.0 200 OK\r\nvia: first\r\nVia: second\r\n\r\n")
        self.assertEqual(h.get_all("Via"), ["first", "second"])
