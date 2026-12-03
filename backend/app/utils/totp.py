"""Small dependency-free RFC 6238 TOTP implementation."""
import base64
import hashlib
import hmac
import struct
import time
import secrets
from urllib.parse import quote, urlencode


def generate_secret() -> str:
    """Return a 160-bit Base32 secret suitable for authenticator apps."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _key(secret: str) -> bytes:
    clean = "".join(secret.strip().split()).upper()
    if not clean or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567" for ch in clean):
        raise ValueError("Invalid Base32 TOTP secret.")
    return base64.b32decode(clean + "=" * ((8 - len(clean) % 8) % 8), casefold=True)


def code_for_counter(secret: str, counter: int, digits: int = 6) -> str:
    digest = hmac.new(_key(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(binary % (10 ** digits)).zfill(digits)


def matching_counter(secret: str, code: str, *, at_time: float | None = None, window: int = 1) -> int | None:
    """Return the matching 30-second counter, allowing one adjacent step for clock drift."""
    candidate = code.strip()
    if len(candidate) != 6 or not candidate.isdigit():
        return None
    now = time.time() if at_time is None else at_time
    current = int(now // 30)
    for counter in range(current - window, current + window + 1):
        if counter >= 0 and hmac.compare_digest(code_for_counter(secret, counter), candidate):
            return counter
    return None


def provisioning_uri(secret: str, account: str, issuer: str = "MeetFlow") -> str:
    label = quote(f"{issuer}:{account}", safe="")
    params = urlencode({"secret": secret, "issuer": issuer, "algorithm": "SHA1", "digits": 6, "period": 30})
    return f"otpauth://totp/{label}?{params}"
