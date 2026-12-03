"""Time-based one-time passwords (RFC 6238, SHA-1, 6 digits, 30 seconds) for local accounts.

With Supabase configured, Supabase Auth runs MFA itself; this is only for the SQLite store.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
import urllib.parse

STEP = 30
DIGITS = 6
ISSUER = "CloudForge"


def _now() -> float:
    return time.time()


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def uri(secret: str, account: str) -> str:
    label = urllib.parse.quote(f"{ISSUER}:{account}", safe=":")
    query = urllib.parse.urlencode({"secret": secret, "issuer": ISSUER, "digits": DIGITS})
    return f"otpauth://totp/{label}?{query}"


def _at(secret: str, step: int) -> str:
    key = base64.b32decode(secret)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def code(secret: str, when: float | None = None) -> str:
    return _at(secret, int((_now() if when is None else when) // STEP))


def verify(secret: str, given: str, when: float | None = None) -> int | None:
    """The time step the code belongs to, allowing one step of clock drift; None if wrong.

    The caller stores the step and refuses it or any earlier step next time, so a code
    cannot be used twice.
    """
    given = given.strip().replace(" ", "")
    if len(given) != DIGITS or not given.isdigit():
        return None
    now = int((_now() if when is None else when) // STEP)
    for step in (now - 1, now, now + 1):
        if hmac.compare_digest(_at(secret, step), given):
            return step
    return None
