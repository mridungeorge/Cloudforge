"""The Supabase Auth calls behind password reset and MFA, against a fake transport.
Covers FR-19 (sign-in). The live stack is exercised by test_supabase.py."""

import base64
import json
from typing import Any

import pytest
from cloudforge.supabase import SupabaseAuth, _Refused, claims


def jwt(**payload: Any) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"header.{body}.signature"


class Fake:
    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, str, str | None, Any]] = []

    def send(self, method: str, path: str, key: str, token: str | None = None, body: Any = None,
             parse: Any = None) -> Any:  # fmt: skip
        self.calls.append((method, path, token, body))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def auth(*answers: Any) -> tuple[SupabaseAuth, Fake]:
    client = SupabaseAuth("http://127.0.0.1:1", "anon")
    fake = Fake(*answers)
    client._http = fake  # type: ignore[assignment]
    return client, fake


SESSION = {
    "access_token": jwt(aal="aal2"),
    "refresh_token": "r",
    "user": {"id": "u", "email": "a@b.co"},
}


def test_user_reports_aal_and_the_verified_factor() -> None:
    token = jwt(aal="aal1", sub="u")
    client, _ = auth(
        {
            "id": "u",
            "email": "a@b.co",
            "factors": [
                {"id": "f1", "factor_type": "totp", "status": "verified"},
                {"id": "f2", "factor_type": "totp", "status": "unverified"},
            ],
        }
    )
    found = client.user(token)
    assert found == {
        "id": "u", "email": "a@b.co", "aal": "aal1", "mfa": True, "factor": "f1",
        "unverified": ["f2"],
    }  # fmt: skip
    assert claims("not a token") == {}


def test_recover_hides_whether_the_account_exists() -> None:
    client, fake = auth(_Refused(400, {"error_code": "user_not_found"}))
    client.recover("a@b.co", "http://127.0.0.1:3000/reset")
    method, path, _, body = fake.calls[0]
    assert method == "POST" and path.startswith("/auth/v1/recover?redirect_to=http")
    assert body == {"email": "a@b.co"}


def test_update_password_uses_the_link_token_and_reports_expiry() -> None:
    client, fake = auth(None, _Refused(401, {"msg": "expired"}))
    client.update_password("link-token", "a long new password")
    assert fake.calls[0] == (
        "PUT",
        "/auth/v1/user",
        "link-token",
        {"password": "a long new password"},
    )
    with pytest.raises(PermissionError):
        client.update_password("old", "a long new password")


def test_verify_challenges_then_returns_an_aal2_session() -> None:
    client, fake = auth({"id": "challenge"}, SESSION)
    session = client.verify("t", "f1", "123456")
    assert session is not None and claims(session.access_token)["aal"] == "aal2"
    assert fake.calls[1][3] == {"challenge_id": "challenge", "code": "123456"}
    wrong, _ = auth({"id": "c"}, _Refused(422, {"error_code": "mfa_verification_failed"}))
    assert wrong.verify("t", "f1", "000000") is None


def test_enroll_returns_the_secret_and_uri() -> None:
    client, fake = auth(
        {"id": "f9", "totp": {"secret": "ABC", "uri": "otpauth://totp/x", "qr_code": "svg"}}
    )
    assert client.enroll("t") == {"factor_id": "f9", "secret": "ABC", "uri": "otpauth://totp/x"}
    assert fake.calls[0][3] == {"factor_type": "totp", "friendly_name": "CloudForge"}
