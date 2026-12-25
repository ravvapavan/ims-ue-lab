"""UE-A dashboard access policy. UE-B and MF use private peer listeners."""

import base64
import hmac
import os
import ssl
from pathlib import Path

from aiohttp import web


def tls_context():
    directory = os.getenv("DASHBOARD_TLS_DIR")
    if not directory:
        return None
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(Path(directory) / "tls.crt", Path(directory) / "tls.key")
    return context


def access_policy():
    expected = None
    if os.getenv("DASHBOARD_AUTH") == "true":
        user = os.environ["DASHBOARD_USERNAME"]
        password = os.environ["DASHBOARD_PASSWORD"]
        if (
            not user
            or not password
            or ":" in user
            or any(c in user + password for c in "\r\n")
        ):
            raise ValueError("Invalid dashboard Secret. Check username and password.")
        expected = base64.b64encode(f"{user}:{password}".encode())
    edge = os.getenv("DASHBOARD_EDGE_TLS") == "true"

    @web.middleware
    async def check(request, handler):
        if expected is not None:
            scheme, _, token = request.headers.get("Authorization", "").partition(" ")
            if scheme.lower() != "basic" or not hmac.compare_digest(
                token.encode(), expected
            ):
                raise web.HTTPUnauthorized(
                    headers={
                        "WWW-Authenticate": 'Basic realm="UE Lab", charset="UTF-8"',
                        "Cache-Control": "no-store",
                    }
                )
        # Edge termination changes the backend scheme, never the public Host.
        # Do not trust caller-supplied X-Forwarded-* to expand allowed origins.
        origin = request.headers.get("Origin")
        if origin is not None or request.path.startswith("/media/"):
            allowed = {f"{request.scheme}://{request.host}"}
            if edge:
                allowed.add(f"https://{request.host}")
            if origin not in allowed:
                raise web.HTTPForbidden(text="Dashboard origin mismatch")
        response = await handler(request)
        if expected is not None and not response.prepared:
            response.headers["Cache-Control"] = "no-store"
        return response

    return check
