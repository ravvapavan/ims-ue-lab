"""Isolated test fixture for local accounts. No external forwarding."""

import hashlib, hmac, os, re, secrets, socket, time
from urllib.request import parse_http_list, parse_keqv_list
from email.parser import Parser

domain = "ims.lab.invalid"
users = {
    str(10001 + i): os.environ[f"UE_{chr(65+i)}_PASSWORD"]
    for i in range(int(os.getenv("UE_COUNT", "2")))
}
registrations = {}
transactions = {}
nonces = {}
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("0.0.0.0", 5060))
route = "<sip:proxy:5060;lr>"


def verify(raw, method, user, uri):
    p = parse_keqv_list(parse_http_list(raw[7:]))
    nonce = nonces.pop((user, method), None)
    if (
        not nonce
        or p["nonce"] != nonce
        or p["uri"] != uri
        or p["username"] != user
        or p["realm"] != domain
    ):
        return False
    H = lambda s: hashlib.sha256(s.encode()).hexdigest()
    a = H(f"{user}:{domain}:{users[user]}")
    b = H(f"{method}:{uri}")
    expected = H(":".join([a, nonce, p["nc"], p["cnonce"], "auth", b]))
    return hmac.compare_digest(expected, p["response"])


def process(packet, source):
    head, _, body = packet.decode().partition("\r\n\r\n")
    line, rows = head.split("\r\n", 1)
    h = Parser().parsestr(rows)
    method, uri, _ = line.split(" ", 2)
    key = (h["Call-ID"], h["CSeq"])
    if method == "SIP/2.0":
        dest = transactions.get(key)
        if dest and source == dest[1]:
            sock.sendto(
                re.sub(r"(?im)^Via: [^\r]+\r\n", "", packet.decode(), count=1).encode(),
                dest[0],
            )
        return
    user = re.search(r"sip:([^@]+)@", h["From"])[1]
    target = re.search(r"sip:([^@]+)@", h["To"])[1]
    if user not in users:
        return

    def reply(code, extra=""):
        text = f"SIP/2.0 {code}\r\n"
        for k in ("Via", "From", "To", "Call-ID", "CSeq"):
            text += k + ": " + h[k] + "\r\n"
        sock.sendto((text + extra + "Content-Length: 0\r\n\r\n").encode(), source)

    if target not in users:
        if (
            method == "INVITE"
            and user in registrations
            and registrations[user][0] == source
        ):
            reply("404 Not Found")
        return
    if method in ("REGISTER", "INVITE"):
        reg = method == "REGISTER"
        expected = "sip:" + domain if reg else f"sip:{target}@{domain}"
        if not reg and ";tag=" in h["To"] and target in registrations:
            addr, port = registrations[target][0]
            expected = f"sip:{target}@{addr}:{port};transport=udp"
        if uri != expected:
            return reply("400 Wrong URI")
        auth = h["Authorization" if reg else "Proxy-Authorization"]
        if not auth:
            nonce = nonces[user, method] = secrets.token_hex(14)
            name = "WWW-Authenticate" if reg else "Proxy-Authenticate"
            return reply(
                "401 Unauthorized" if reg else "407 Proxy Authentication Required",
                f'{name}: Digest realm="{domain}", nonce="{nonce}", algorithm=SHA-256, qop="auth"\r\n',
            )
        if not verify(auth, method, user, uri):
            return reply("403 Forbidden")
        if reg:
            ttl = min(15, int(h["Expires"]))
            if ttl:
                registrations[user] = (source, time.monotonic() + ttl)
            else:
                registrations.pop(user, None)
            print(user, "REGISTER", ttl, flush=True)
            return reply(
                "200 OK",
                f'Contact: {h["Contact"]};expires={ttl}\r\nService-Route: {route}\r\nFeature-Caps: *;+g.3gpp.datachannel\r\n',
            )
        if h["Route"] != route:
            return reply("400 Missing Service Route")
    if method == "ACK" and ";tag=" not in h["To"]:
        return
    if method not in ("INVITE", "ACK", "BYE", "CANCEL"):
        return
    if any(
        n not in registrations or registrations[n][1] < time.monotonic()
        for n in (user, target)
    ):
        return reply("480 Temporarily Unavailable")
    if source != registrations[user][0]:
        return
    dest = registrations[target][0]
    transactions[key] = (source, dest)
    if len(transactions) > 128:
        transactions.pop(next(iter(transactions)))
    rows = re.sub(r"(?im)^(?:Proxy-Authorization|Route): [^\r]+(?:\r\n|$)", "", rows)
    prefix = f"Via: SIP/2.0/UDP proxy:5060;branch=z9hG4bK{secrets.token_hex(8)}\r\n"
    if method == "INVITE":
        prefix += f"Record-Route: {route}\r\n"
    print(user, method, target, flush=True)
    sock.sendto(
        (line + "\r\n" + prefix + rows.rstrip() + "\r\n\r\n" + body).encode(), dest
    )


while True:
    try:
        process(*sock.recvfrom(65535))
    except Exception as exc:
        print("Rejected malformed packet", type(exc).__name__, flush=True)
