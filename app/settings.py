"""Shared lab profile. Only UE-A writes, both peers read."""

import json, os, re, tempfile
from ipaddress import IPv4Address
from pathlib import Path
import yaml
from urllib.parse import urlsplit

capacity = int(os.getenv("CONFERENCE_MAX_PARTICIPANTS", "3"))
if not 3 <= capacity <= 8:
    raise ValueError("Conference capacity must be 3 through 8")
count = int(os.getenv("UE_COUNT", "2"))
if not 2 <= count <= 26:
    raise ValueError("UE_COUNT must be 2 through 26")
keys = "abcdefghijklmnopqrstuvwxyz"[:count]
root = Path(__file__).resolve().parent
managed = os.getenv("UE_CONFIG_MANAGED", "").lower() == "true"
config_dir = root / "config" if (root / "config").is_dir() else root.parent / "config"
path = Path(os.getenv("UE_SETTINGS_DIR", root / ".state")) / "profile.json"
network = "domain pcscf_ip pcscf_port registration_expiry auto_register realm outbound_route sketch dc_url dc_sha256".split()
account = "subscriber auth_username local_ip advertised_ip sip_port audio_port adc_port video_port".split()


def defaults():
    folder = Path(os.getenv("IMS_CONFIG_DIR", config_dir))

    def read(name):
        return yaml.safe_load((folder / (name + ".yaml")).read_text())

    d = read("ims")
    d["mode"] = os.getenv("UE_MODE", d["mode"])
    if os.getenv("IMS_SKETCH"):
        d["ims"]["sketch"] = os.environ["IMS_SKETCH"].lower() == "true"
    for k in keys:
        d[k] = read("ue-" + k)
        d[k].setdefault("video_port", 5066 if k == "a" else 5076)
    return d


def load():
    d = json.loads(path.read_text()) if not managed and path.exists() else defaults()
    for k, port in (("a", 5066), ("b", 5076)):
        d[k].setdefault("video_port", port)
    return d


def public(d):
    return {
        "mode": d["mode"],
        **{
            k: {f: d[k].get(f, "") for f in fields}
            for k, fields in [("ims", network), *((key, account) for key in keys)]
        },
    }


def save(d):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(d, f)
    os.replace(f.name, path)


def parse(data, old):
    d = defaults()
    if data["mode"] not in ("direct", "ims"):
        raise ValueError("Invalid mode")
    d["mode"] = data["mode"]
    for k, fields in [("ims", network), ("a", account), ("b", account)]:
        for field in fields:
            v = (
                data[k].get(field, "")
                if field.startswith("dc_")
                else data[k].get(field, old[k].get(field))
            )
            if field.endswith("_port") or field == "registration_expiry":
                if type(v) != int or not 1 <= v <= (
                    2147483647 if field == "registration_expiry" else 65535
                ):
                    raise ValueError("Check " + field)
            elif field in ("sketch", "auto_register"):
                if type(v) != bool:
                    raise ValueError("Invalid switch")
            else:
                if not isinstance(v, str) or not re.fullmatch(r"[ -~]{0,255}", v):
                    raise ValueError("Invalid " + field)
                v = v.strip()
                if field in ("domain", "pcscf_ip") and not re.fullmatch(
                    r"[a-zA-Z0-9][a-zA-Z0-9.-]*", v
                ):
                    raise ValueError("Enter a host or IPv4 address for " + field)
                if field in ("subscriber", "auth_username") and not re.fullmatch(
                    r"[a-zA-Z0-9+_.%-]+"
                    + (r"(@[a-zA-Z0-9.-]+)?" if field == "auth_username" else ""),
                    v,
                ):
                    raise ValueError("Check " + field)
                if field in ("local_ip", "advertised_ip") and v:
                    IPv4Address(v)
            d[k][field] = v
    url = d["ims"]["dc_url"]
    pin = d["ims"]["dc_sha256"].lower()
    if url:
        u = urlsplit(url)
        if (
            u.scheme not in ("http", "https")
            or not u.hostname
            or u.username is not None
            or u.port == 0
            or any(c in url for c in " ?#\\")
            or u.path in ("", "/")
        ):
            raise ValueError(
                "Enter a direct HTTP(S) module URL without credentials, query or fragment."
            )
    if pin and (not url or not re.fullmatch("[0-9a-f]{64}", pin)):
        raise ValueError(
            "Provide a module URL and a 64-digit SHA-256 or clear the hash."
        )
    d["ims"]["dc_sha256"] = pin
    if d["a"]["subscriber"] == d["b"]["subscriber"]:
        raise ValueError("Use different subscribers")
    for k in keys:
        a = d[k]
        media = [a[f] for f in ("audio_port", "adc_port", "video_port")]
        if (
            len(set([a["sip_port"], *media, *(v + 1 for v in media)])) != 7
            or max(media) >= 65535
        ):
            raise ValueError(
                "Reserve each media port and its next port for the second call"
            )
        pw = data[k].get("password", "")
        if not isinstance(pw, str) or len(pw) > 512:
            raise ValueError("Invalid password")
        changed = any(
            old["ims"].get(f, "") != d["ims"][f]
            for f in ("domain", "pcscf_ip", "pcscf_port", "realm", "outbound_route")
        ) or any(old[k][f] != a[f] for f in ("subscriber", "auth_username"))
        if changed and not pw:
            raise ValueError(
                "Re-enter the password for UE-"
                + k.upper()
                + " after changing network or identity"
            )
        a["password"] = pw or old[k].get("password", "")
    return d
