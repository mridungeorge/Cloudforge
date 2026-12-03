"""Time-based one-time codes for local accounts (RFC 6238). Covers the MFA in brief section 12."""

import base64

from cloudforge import totp

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


def test_matches_the_rfc_6238_vectors() -> None:
    # RFC 6238 appendix B, SHA-1, last six digits of the eight-digit values.
    for when, expected in [(59, "287082"), (1111111109, "081804"), (1234567890, "005924")]:
        assert totp.code(RFC_SECRET, when) == expected


def test_accepts_one_step_either_side_and_says_which() -> None:
    now = 1234567890
    step = now // 30
    assert totp.verify(RFC_SECRET, totp.code(RFC_SECRET, now), now) == step
    assert totp.verify(RFC_SECRET, totp.code(RFC_SECRET, now - 30), now) == step - 1
    assert totp.verify(RFC_SECRET, totp.code(RFC_SECRET, now + 30), now) == step + 1
    assert totp.verify(RFC_SECRET, totp.code(RFC_SECRET, now - 90), now) is None
    assert totp.verify(RFC_SECRET, "abc", now) is None
    assert totp.verify(RFC_SECRET, "", now) is None


def test_new_secrets_are_random_and_make_an_otpauth_uri() -> None:
    first, second = totp.new_secret(), totp.new_secret()
    assert first != second and len(base64.b32decode(first)) == 20
    uri = totp.uri(first, "ann@example.com")
    assert uri.startswith("otpauth://totp/CloudForge:ann%40example.com?")
    assert f"secret={first}" in uri and "issuer=CloudForge" in uri
