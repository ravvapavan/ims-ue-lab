import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
import settings


class ProfileTests(unittest.TestCase):
    def test_password(self):
        old = settings.defaults()
        old["a"]["password"] = "fixture"
        d = settings.public(old)
        self.assertNotIn("password", str(d))
        self.assertEqual(settings.parse(d, old)["a"]["password"], "fixture")
        d["ims"]["pcscf_ip"] = "other.invalid"
        with self.assertRaises(ValueError):
            settings.parse(d, old)

    def test_storage(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
            settings, "path", Path(folder) / "profile.json"
        ):
            d = settings.defaults()
            settings.save(d)
            self.assertEqual(settings.load(), d)
            self.assertEqual(settings.path.stat().st_mode & 0o777, 0o600)

    def test_invalid(self):
        old = settings.defaults()
        for section, key, value in [
            ("a", "subscriber", "10002"),
            ("b", "sip_port", 5072),
            ("ims", "realm", "x\r\ny"),
            ("ims", "pcscf_port", 0),
            ("ims", "dc_url", "file:///tmp/app.js"),
            ("ims", "dc_url", "https://user:pass@example.org/app.js"),
            ("ims", "dc_url", "https://example.org/app.js?token=x"),
            ("ims", "dc_sha256", "invalid"),
        ]:
            d = settings.public(old)
            d[section][key] = value
            with self.assertRaises(ValueError):
                settings.parse(d, old)
