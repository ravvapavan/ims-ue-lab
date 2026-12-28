"""IPv4 UDP lab SIP profile. SIP identities, proxy hop and media are distinct."""

import asyncio
import hashlib
import ipaddress
import os
import re
import secrets
import socket
import time
from email.parser import Parser
from urllib.request import parse_http_list, parse_keqv_list

import settings


def token():
    return secrets.token_hex(12)


def uri(value):
    return re.search(r"sip:[^>\s,]+", value, re.I)[0]


def headers(packet):
    head, _, body = packet.partition("\r\n\r\n")
    line, rows = head.split("\r\n", 1)
    return line, Parser().parsestr(re.sub(r"\r\n[ \t]+", " ", rows)), body


def quoted(value):
    if any(ord(c) < 32 for c in value):
        raise ValueError("Invalid SIP field")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def digest(challenges, user, password, method, target, realm):
    """Single-use challenge response. Prefer SHA-256 to legacy MD5."""
    choices = []
    for raw in challenges:
        if not raw.lower().startswith("digest "):
            continue
        params = {
            k.lower(): v for k, v in parse_keqv_list(parse_http_list(raw[7:])).items()
        }
        alg = params.get("algorithm", "MD5").upper()
        if alg in ("SHA-256", "MD5") and (not realm or params.get("realm") == realm):
            if not params.get("qop") or "auth" in params["qop"].replace(
                " ", ""
            ).lower().split(","):
                choices.append((alg, params))
    if not choices:
        raise ValueError("Unsupported Digest challenge or realm")
    alg, p = max(choices, key=lambda x: x[0])

    def H(text):
        return hashlib.new(alg.replace("-", "").lower(), text.encode()).hexdigest()

    a1 = H(user + ":" + p["realm"] + ":" + password)
    a2 = H(method + ":" + target)
    fields = dict(username=user, realm=p["realm"], nonce=p["nonce"], uri=target)
    extra = "algorithm=" + alg
    middle = p["nonce"]
    if p.get("qop"):
        cn = token()
        middle += ":00000001:" + cn + ":auth"
        extra += ", qop=auth, nc=00000001, cnonce=" + quoted(cn)
    fields["response"] = H(a1 + ":" + middle + ":" + a2)
    if "opaque" in p:
        fields["opaque"] = p["opaque"]
    return (
        "Digest "
        + ", ".join(k + "=" + quoted(v) for k, v in fields.items())
        + ", "
        + extra
    )


def endpoint(body, media):
    parts = re.split(r"(?m)^m=", body)
    for part in parts[1:]:
        if part.startswith(media + " "):
            port = int(part.split()[1])
            if not port:
                return None
            addr = re.search(r"(?m)^c=IN IP4 (\S+)", part) or re.search(
                r"(?m)^c=IN IP4 (\S+)", parts[0]
            )
            ip = ipaddress.IPv4Address(addr[1])
            if ip.is_multicast or ip.is_unspecified or not 0 < port < 65536:
                raise ValueError("Unsupported media endpoint")
            return str(ip), port


def config(side):
    doc = settings.load()
    mode = doc["mode"]
    if mode == "direct":
        return None
    if mode != "ims":
        raise ValueError("Expected direct or ims mode")
    return IMS(doc["ims"], doc[settings.keys[side]], doc["a" if side else "b"])


class IMS:
    def __init__(self, cfg, account, other):
        self.cfg = cfg
        self.account = account
        self.domain = cfg["domain"]
        self.number = str(account["subscriber"])
        self.aor = f"sip:{self.number}@{self.domain}"
        self.default_number = str(other["subscriber"])
        self.target = f"sip:{other['subscriber']}@{self.domain}"
        self.registrar = "sip:" + self.domain
        self.password = account.get("password") or os.getenv(account["password_env"])
        if not self.password:
            raise ValueError("Missing IMS credential in " + account["password_env"])
        if (
            cfg["transport"].upper() != "UDP"
            or cfg["authentication"].lower() != "digest"
        ):
            raise ValueError("Only UDP and SIP Digest are supported")
        self.expiry = int(cfg["registration_expiry"])
        self.ports = [
            account[x] for x in ("sip_port", "audio_port", "adc_port", "video_port")
        ]
        if (
            len(set(self.ports + [p + 1 for p in self.ports[1:]])) != 7
            or max(self.ports[1:]) >= 65535
            or any(not 0 < p < 65536 for p in self.ports)
            or self.expiry < 1
        ):
            raise ValueError("Check UE ports and registration expiry")
        for value in (self.aor, self.target, cfg.get("outbound_route", "")):
            if re.search(r"[\r\n]", value):
                raise ValueError("Invalid configuration")
        self.sketch = str(cfg["sketch"]).lower() == "true"
        self.regid = token()
        self.regtag = token()
        self.seq = 0
        self.state = "Unregistered"
        self.until = 0
        self.service = []
        self.refresh = self.timer = None
        self.capability = False
        self.routes = []
        self.pending = None
        self.dialog_timer = None

    def bind(self, ue):
        self.ue = ue
        self.proxy = (
            socket.gethostbyname(self.cfg["pcscf_ip"]),
            int(self.cfg["pcscf_port"]),
        )
        self.ip = str(ipaddress.IPv4Address(self.account.get("advertised_ip") or ue.ip))
        self.address = f"{self.ip}:{self.ports[0]}"
        self.contact = f"<sip:{self.number}@{self.address};transport=udp>"

    def status(self):
        return dict(
            mode="ims",
            subscriber=self.number,
            registration=self.state,
            expires=max(0, int(self.until - time.monotonic())),
            dc_capable=self.capability,
            proxy=f"{self.proxy[0]}:{self.proxy[1]}",
            sketch=self.sketch,
        )

    def via(self):
        return "SIP/2.0/UDP " + self.address + ";branch=z9hG4bK" + token() + ";rport"

    def emit(self, start, fields, body=""):
        lines = [start] + [f"{k}: {v}" for k, v in fields]
        if body:
            lines.append("Content-Type: application/sdp")
        lines.extend([f"Content-Length: {len(body.encode())}", "", body])
        msg = "\r\n".join(lines)
        self.ue.sig.socket.sendto(msg.encode())
        self.ue.note("TX  " + msg)
        return msg.encode()

    def auth(self, h, code, method, target):
        proxy = code == 407
        name = "Proxy-Authenticate" if proxy else "WWW-Authenticate"
        key = "Proxy-Authorization" if proxy else "Authorization"
        return key, digest(
            h.get_all(name, []),
            str(self.account["auth_username"]),
            self.password,
            method,
            target,
            self.cfg.get("realm"),
        )

    def cancel_reg(self):
        for handle in (self.timer, self.refresh):
            if handle:
                handle.cancel()
        self.pending = None

    def register(self, remove=False, attempt=0, auth=None):
        self.cancel_reg()
        self.state = "Deregistering" if remove else "Registering"
        self.seq += 1
        self.pending = (remove, attempt)
        self.regvia = self.via()
        feature = ';+sip.app-subtype="webrtc-datachannel"' if self.sketch else ""
        fields = [
            ("Via", self.regvia),
            ("Max-Forwards", 70),
            ("From", f"<{self.aor}>;tag={self.regtag}"),
            ("To", f"<{self.aor}>"),
            ("Call-ID", self.regid),
            ("CSeq", f"{self.seq} REGISTER"),
            ("Contact", self.contact + feature),
            ("Expires", 0 if remove else self.expiry),
        ]
        if auth:
            fields.append(auth)
        packet = self.emit(f"REGISTER {self.registrar} SIP/2.0", fields)

        def retry(n):
            if n == 5:
                self.fail("REGISTER timeout")
                return
            self.ue.sig.socket.sendto(packet)
            self.ue.note("TX  " + packet.decode())
            self.timer = asyncio.get_running_loop().call_later(
                min(2**n, 4), retry, n + 1
            )

        self.timer = asyncio.get_running_loop().call_later(0.5, retry, 0)

    def fail(self, why):
        self.cancel_reg()
        self.state = "Failed"
        self.capability = False
        self.until = 0
        self.service = []
        self.ue.note(why)

    def response(self, h, code):
        if (
            not self.pending
            or h["Call-ID"] != self.regid
            or h["CSeq"] != f"{self.seq} REGISTER"
            or self.regvia.split("branch=")[1].split(";")[0] not in h.get("Via", "")
            or code < 200
        ):
            return
        remove, attempt = self.pending
        self.cancel_reg()
        try:
            if code in (401, 407) and attempt < 1:
                self.register(
                    remove, attempt + 1, self.auth(h, code, "REGISTER", self.registrar)
                )
                return
            if (
                code == 423
                and not remove
                and attempt < 2
                and self.expiry < int(h["Min-Expires"]) <= 86400
            ):
                self.expiry = int(h["Min-Expires"])
                self.register(attempt=0)
                return
            if code != 200:
                self.fail(f"REGISTER failed ({code})")
                return
            self.service = h.get_all("Service-Route", [])
            self.capability = "g.3gpp.datachannel" in ",".join(
                h.get_all("Feature-Caps", [])
            )
            contact = next(
                (
                    v
                    for row in h.get_all("Contact", [])
                    for v in row.split(",")
                    if self.address in v
                ),
                "",
            )
            exp = re.search(r";expires=(\d+)", contact, re.I)
            seconds = (
                0 if remove else int(exp[1] if exp else h.get("Expires", self.expiry))
            )
            if seconds <= 0:
                self.state = "Unregistered"
                self.service = []
                self.capability = False
                self.until = 0
                return
            self.until = time.monotonic() + seconds
            self.state = "Registered"
            self.refresh = asyncio.get_running_loop().call_later(
                0.8 * seconds, self.register
            )
        except Exception:
            self.fail("Invalid registration response or unsupported challenge")

    def reply(self, h, code, body=""):
        to = h["To"]
        if ";tag=" not in to:
            to += ";tag=" + self.ue.tag
        fields = [("Via", v) for v in h.get_all("Via", [])]
        fields += [("Record-Route", r) for r in h.get_all("Record-Route", [])]
        fields.extend(
            [
                ("To", to),
                ("From", h["From"]),
                ("Call-ID", h["Call-ID"]),
                ("CSeq", h["CSeq"]),
                ("Contact", self.contact),
            ]
        )
        self.emit("SIP/2.0 " + code, fields, body)

    def request(self, method, auth=None, error_ack=False, body=None):
        ue = self.ue
        initial = ue.state != "Connected" and (
            method in ("INVITE", "CANCEL") or error_ack
        )
        target = self.target if initial else self.dialog_uri
        if method == "INVITE":
            self.invvia = self.via()
        via = self.invvia if method in ("INVITE", "CANCEL") or error_ack else self.via()
        routes = self.routes
        if initial:
            routes = [r for r in [self.cfg.get("outbound_route"), *self.service] if r]
        fields = [
            ("Via", via),
            ("Max-Forwards", 70),
            ("From", self.from_header),
            ("To", self.to_header),
            ("Call-ID", ue.call),
            ("CSeq", f"{self.cseq} {method}"),
            ("Contact", self.contact),
        ]
        fields.extend(("Route", v) for v in routes)
        if auth:
            fields.append(auth)
        self.emit(
            f"{method} {target} SIP/2.0",
            fields,
            (body or ue.sdp) if method == "INVITE" else "",
        )

    def timer_stop(self):
        if self.dialog_timer:
            if self.dialog_timer != asyncio.current_task():
                self.dialog_timer.cancel()

    def arm(self):
        self.timer_stop()

        async def expire():
            await asyncio.sleep(64)
            async with self.ue.lock:
                if self.ue.state in ("Incoming", "Answering", "Calling"):
                    self.ue.note("Call setup timeout")
                    await self.ue.reset()

        self.dialog_timer = asyncio.create_task(expire())

    async def action(self, cmd):
        ue = self.ue
        if cmd in ("register", "deregister"):
            if ue.state != "Idle" or self.pending:
                return False
            self.register(cmd == "deregister")
        elif cmd == "call" and ue.state == "Idle" and self.state == "Registered":
            await ue.prepare(True)
            ue.call = token()
            self.cseq = 1
            self.from_header = f"<{self.aor}>;tag={ue.tag}"
            self.to_header = f"<{self.target}>"
            self.routes = []
            self.dialog_uri = self.target
            ue.state = "Calling"
            self.request("INVITE")
            self.arm()
        elif cmd == "answer" and ue.state == "Incoming":
            ue.state = "Answering"
            self.reply(ue.invite, "200 OK", ue.sdp)
        elif cmd == "reject" and ue.state == "Incoming":
            self.reply(ue.invite, "486 Busy Here")
            await ue.reset()
        elif cmd == "end" and ue.state == "Connected":
            self.cseq += 1
            self.request("BYE")
            await ue.reset()
        else:
            return False
        return True

    def media(self, body):
        ue = self.ue
        audio = endpoint(body, "audio")
        if not audio or not re.search(r"(?m)^m=audio \d+ RTP/AVP [^\r\n]*\b8\b", body):
            raise ValueError("PCMA payload 8 required")
        ue.audio.destination = audio
        ue.note(f"RTP destination {audio}")

    async def incoming(self, packet):
        ue = self.ue
        line, h, body = headers(packet)
        code = int(line.split()[1]) if line.startswith("SIP/2.0 ") else 0
        if code and h["CSeq"].endswith(" REGISTER"):
            self.response(h, code)
            return
        if await ue.midcall(line, h, body):
            return
        if line.startswith("INVITE "):
            if self.state not in ("Registered", "Registering"):
                ue.tag = token() if not ue.call else ue.tag
                self.reply(h, "480 Temporarily Unavailable")
                return
            if ue.state != "Idle":
                if h["Call-ID"] == ue.call and ue.state in ("Incoming", "Answering"):
                    if ue.state == "Incoming":
                        self.reply(h, "180 Ringing")
                    else:
                        self.reply(h, "200 OK", ue.sdp)
                else:
                    self.reply(h, "486 Busy Here")
                return
            try:
                await ue.prepare(False, body)
                self.media(body)
                self.dialog_uri = uri(h["Contact"] or h["From"])
            except Exception:
                self.reply(h, "488 Not Acceptable Here")
                await ue.reset()
                return
            for m in re.findall(r"(?m)^m=([^\r\n]+)", body):
                if not m.startswith(("audio ", "application ", "video ")):
                    kind, _, proto, fmt = m.split(None, 3)
                    ue.sdp += f"m={kind} 0 {proto} {fmt}\r\n"
            ue.call, ue.invite, ue.answer = h["Call-ID"], h, body
            self.from_header = h["To"] + ";tag=" + ue.tag
            self.to_header = h["From"]
            self.cseq = 0
            self.routes = h.get_all("Record-Route", [])
            source = re.search(r"(?i)sip:([^@;>]+)@", h["From"])
            ue.party = source[1] if source else "Unknown"
            ue.state = "Incoming"
            self.reply(h, "180 Ringing")
            self.arm()
            return
        if h["Call-ID"] != ue.call or not ue.call:
            return
        if code >= 200 and h["CSeq"] == f"{self.cseq} INVITE" and ue.caller:
            if ue.state == "Connected" and code < 300:
                self.request("ACK")
                return
            if ue.state != "Calling":
                return
            self.to_header = h["To"]
            if code >= 300:
                self.request("ACK", error_ack=True)
                if not ue.cancelling and code in (401, 407) and self.cseq == 1:
                    self.cseq += 1
                    self.to_header = f"<{self.target}>"
                    try:
                        self.request(
                            "INVITE", self.auth(h, code, "INVITE", self.target)
                        )
                        return
                    except ValueError:
                        ue.note("Unsupported INVITE challenge")
                await ue.reset()
                return
            self.dialog_uri = uri(h["Contact"] or self.target)
            self.routes = list(
                reversed(
                    [
                        v.strip()
                        for r in h.get_all("Record-Route", [])
                        for v in r.split(",")
                    ]
                )
            )
            self.request("ACK")
            if ue.cancelling:
                self.cseq += 1
                self.request("BYE")
                await ue.reset()
                return
            try:
                self.media(body)
            except Exception:
                self.cseq += 1
                self.request("BYE")
                await ue.reset()
                return
            self.timer_stop()
            ue.start(body)
        elif line.startswith("ACK ") and ue.state == "Answering":
            self.timer_stop()
            ue.start(ue.answer)
        elif line.startswith("BYE "):
            self.reply(h, "200 OK")
            await ue.reset()
        elif line.startswith("CANCEL ") and ue.state == "Incoming":
            self.reply(h, "200 OK")
            self.reply(ue.invite, "487 Request Terminated")
            await ue.reset()
