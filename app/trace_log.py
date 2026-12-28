"""Sanitize before writing either the UI history or the container trace."""

import os
import re

enabled = os.getenv("UE_TRACE", "true").lower() == "true"


def redact(message):
    message = re.sub(r"\r\n?|\n", "\n", message)
    message = re.sub(r"\n[ \t]+", " ", message)
    message = re.sub(
        r"(?im)^((?:proxy-)?(?:authorization|authentication-info|authenticate)|www-authenticate|cookie|set-cookie|p-media-authorization)[ \t]*:.*$",
        r"\1: [redacted]",
        message,
    )
    message = re.sub(r"(?im)^(a=(?:ice-pwd|crypto):|k=).*", r"\1[redacted]", message)
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "?", message)


def emit(side, slot, mode, message, local=None, peer=None):
    if not enabled:
        return
    prefix = f"UE-{chr(65 + side)} {mode} slot={slot + 1}"
    if local and peer:
        src, dst = (peer, local) if message.startswith("RX ") else (local, peer)
        prefix += f" UDP {src[0]}:{src[1]} -> {dst[0]}:{dst[1]}"
    print(f"{prefix} {message.rstrip()}", flush=True)
