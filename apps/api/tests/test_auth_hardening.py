"""Fixes from the security audit for sign-in, reset, mail, members and model errors."""

import smtplib
import ssl
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import anthropic
import httpx2 as httpx
import pytest
from cloudforge import mail, ratelimit
from cloudforge.llm.client import _translate
from cloudforge.main import app
from cloudforge.projects import get_store
from cloudforge.store import Store
from cloudforge.supabase import Session, SupabaseStore
from fastapi.testclient import TestClient

PASSWORD = "correct horse battery"


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "auth.db")


@pytest.fixture(autouse=True)
def real_sign_in(store: Store) -> Iterator[None]:
    app.dependency_overrides.clear()
    app.dependency_overrides[get_store] = lambda: store
    yield
    app.dependency_overrides.clear()


def person(email: str) -> TestClient:
    client = TestClient(app)
    response = client.post("/v1/auth/signup", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return client


def from_address(address: str) -> TestClient:
    return TestClient(app, client=(address, 50000))


# -- email normalisation ---------------------------------------------------------------------


@pytest.mark.parametrize("email", ["a@example.com\x00", "a\x00@example.com", "a@exa\x07mple.com"])
def test_control_characters_in_an_email_are_refused(email: str) -> None:
    person("a@example.com")
    found = TestClient(app).post("/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert found.status_code == 422


@pytest.mark.parametrize(
    ("method", "path"), [("post", "/v1/auth/recover"), ("put", "/v1/projects/{pid}/members")]
)
def test_other_email_fields_refuse_control_characters_too(method: str, path: str) -> None:
    """Postgres drops a NUL (postgres.py _value), so it must never reach a lookup by email."""
    owner = person("a@example.com")
    pid = owner.post("/v1/projects", json={"name": "p"}).json()["id"]
    body = {"email": "a@example.com\x00"} | ({"role": "viewer"} if method == "put" else {})
    assert getattr(owner, method)(path.format(pid=pid), json=body).status_code == 422


# -- limits ----------------------------------------------------------------------------------


def test_sign_in_attempts_are_limited_per_account_across_addresses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLOUDFORGE_LOGINS_PER_HOUR", "3")
    ratelimit.limiter.clear()
    person("a@example.com")
    guess = {"email": "a@example.com", "password": "x" * 20}
    codes = [
        from_address(f"203.0.113.{n}").post("/v1/auth/login", json=guess).status_code
        for n in range(4)
    ]
    assert codes[:3] == [401, 401, 401]
    assert codes[-1] == 429


def test_reset_mail_to_one_person_is_limited_across_addresses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLOUDFORGE_LOGINS_PER_HOUR", "3")
    ratelimit.limiter.clear()
    sent: list[str] = []
    monkeypatch.setattr(mail, "send", lambda to, subject, body: sent.append(to))
    person("a@example.com")
    codes = [
        from_address(f"203.0.113.{n}")
        .post("/v1/auth/recover", json={"email": "a@example.com"})
        .status_code
        for n in range(4)
    ]
    assert codes[-1] == 429
    assert len(sent) == 3


def test_member_lookups_are_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLOUDFORGE_LOGINS_PER_HOUR", "3")
    ratelimit.limiter.clear()
    owner = person("a@example.com")
    pid = owner.post("/v1/projects", json={"name": "p"}).json()["id"]
    codes = [
        owner.put(
            f"/v1/projects/{pid}/members", json={"email": f"n{n}@example.com", "role": "viewer"}
        ).status_code
        for n in range(4)
    ]
    assert codes[-1] == 429


# -- sign-out --------------------------------------------------------------------------------


def test_sign_out_also_forgets_the_github_token() -> None:
    client = person("a@example.com")
    client.cookies.set("cf_github", "gho_example")
    response = client.post("/v1/auth/logout")
    assert response.status_code == 204
    cleared = [h for h in response.headers.get_list("set-cookie") if h.startswith("cf_github=")]
    assert cleared and "Max-Age=0" in cleared[0]


# -- mail ------------------------------------------------------------------------------------


def test_starttls_checks_the_mail_servers_certificate(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class Smtp:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            pass

        def __enter__(self) -> "Smtp":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def starttls(self, context: ssl.SSLContext | None = None) -> None:
            seen["context"] = context

        def send_message(self, message: object) -> None:
            pass

    monkeypatch.setenv("CLOUDFORGE_SMTP_HOST", "mail.invalid")
    monkeypatch.setattr(smtplib, "SMTP", Smtp)
    mail.send("a@example.com", "subject", "body")
    context = seen["context"]
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


# -- Supabase reset with MFA -----------------------------------------------------------------


class FakeAuth:
    def __init__(self, mfa: bool, aal: str) -> None:
        self.found = {"id": "u1", "email": "a@example.com", "aal": aal, "mfa": mfa}
        self.found["factor"] = "f1" if mfa else None
        self.changed: list[str] = []

    def user(self, token: str) -> dict[str, Any] | None:
        return self.found if token == "link-token" else None

    def verify(self, token: str, factor: str, code: str) -> Session | None:
        if code != "123456":
            return None
        return Session("aal2-token", "refresh", "u1", "a@example.com")

    def update_password(self, token: str, password: str) -> None:
        self.changed.append(token)

    def sign_out(self, token: str, scope: str = "local") -> None:
        pass


def supabase_with(auth: FakeAuth) -> SupabaseStore:
    fake = object.__new__(SupabaseStore)
    fake.auth = auth  # type: ignore[assignment]
    app.dependency_overrides[get_store] = lambda: fake
    return fake


def test_a_supabase_reset_needs_the_second_factor_when_the_account_has_one() -> None:
    auth = FakeAuth(mfa=True, aal="aal1")
    supabase_with(auth)
    client = TestClient(app)
    body = {"token": "link-token", "password": "a different long passphrase"}
    refused = client.post("/v1/auth/reset", json=body)
    assert refused.status_code == 401
    assert refused.headers.get("x-cloudforge-mfa") == "required"
    assert client.post("/v1/auth/reset", json=body | {"code": "000000"}).status_code == 401
    assert auth.changed == []
    assert client.post("/v1/auth/reset", json=body | {"code": "123456"}).status_code == 204
    assert auth.changed == ["aal2-token"]


def test_a_supabase_reset_without_mfa_is_unchanged() -> None:
    auth = FakeAuth(mfa=False, aal="aal1")
    supabase_with(auth)
    body = {"token": "link-token", "password": "a different long passphrase"}
    assert TestClient(app).post("/v1/auth/reset", json=body).status_code == 204
    assert auth.changed == ["link-token"]


# -- model errors ----------------------------------------------------------------------------


def test_provider_error_text_stays_out_of_the_users_message() -> None:
    error = anthropic.APIError(
        "upstream said: key sk-example in org acme", httpx.Request("POST", "https://x"), body=None
    )
    translated = _translate(error)
    assert translated.code == "bad_request"
    assert "sk-example" not in str(translated) and "acme" not in str(translated)


class FakeSignOut:
    """Supabase ends a session only for a live access token."""

    def __init__(self) -> None:
        self.ended: list[str] = []

    def refresh(self, refresh_token: str) -> Session | None:
        return Session("fresh-token", "next", "u1", "a@example.com") if refresh_token else None

    def sign_out(self, token: str, scope: str = "local") -> None:
        if token == "fresh-token":
            self.ended.append(token)


def test_supabase_sign_out_ends_the_session_when_the_access_token_expired() -> None:
    """Security audit X-af1aa33c7c."""
    auth = FakeSignOut()
    supabase_with(auth)  # type: ignore[arg-type]
    client = TestClient(app)
    client.cookies.set("cf_session", "expired-token")
    client.cookies.set("cf_refresh", "refresh-token")
    assert client.post("/v1/auth/logout").status_code == 204
    assert auth.ended == ["fresh-token"]
