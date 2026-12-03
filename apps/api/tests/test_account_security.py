"""Password reset and MFA for local accounts (brief section 12: "Supabase Auth with MFA
available"). Covers FR-19 (sign-in for projects and members)."""

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from cloudforge import mail, totp
from cloudforge.main import app
from cloudforge.projects import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient

PASSWORD = "correct horse battery"
NEW_PASSWORD = "a different long passphrase"


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "accounts.db")


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    monkeypatch.setattr(mail, "send", lambda to, subject, body: out.append((to, subject, body)))
    return out


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    now = [1_800_000_000.0]
    monkeypatch.setattr(totp, "_now", lambda: now[0])
    return now


@pytest.fixture
def ann(store: Store, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("CLOUDFORGE_LOGINS_PER_HOUR", "1000")
    app.dependency_overrides.clear()  # real sign-in for this module
    app.dependency_overrides[get_store] = lambda: store
    client = TestClient(app)
    assert client.post("/v1/auth/signup", json={"email": "ann@example.com", "password": PASSWORD})
    yield client
    app.dependency_overrides.clear()


def log_in(password: str = PASSWORD) -> tuple[TestClient, dict[str, object]]:
    client = TestClient(app)
    found = client.post("/v1/auth/login", json={"email": "ann@example.com", "password": password})
    assert found.status_code == 200, found.text
    return client, found.json()


def test_a_reset_link_sets_a_new_password_once(
    ann: TestClient, sent: list[tuple[str, str, str]]
) -> None:
    assert ann.post("/v1/auth/recover", json={"email": "nobody@example.com"}).status_code == 202
    assert sent == []  # the same answer either way, and no mail for an unknown address
    assert ann.post("/v1/auth/recover", json={"email": "ann@example.com"}).status_code == 202
    [(to, _, body)] = sent
    assert to == "ann@example.com"
    token = re.search(r"/reset#token=([\w-]+)", body).group(1)  # type: ignore[union-attr]

    short = ann.post("/v1/auth/reset", json={"token": token, "password": "short"})
    assert short.status_code == 422
    done = ann.post("/v1/auth/reset", json={"token": token, "password": NEW_PASSWORD})
    assert done.status_code == 204
    assert ann.get("/v1/auth/me").status_code == 401  # every session ends with a reset
    again = ann.post("/v1/auth/reset", json={"token": token, "password": NEW_PASSWORD})
    assert again.status_code == 400
    log_in(NEW_PASSWORD)


def test_an_expired_reset_link_is_refused(
    ann: TestClient, sent: list[tuple[str, str, str]], store: Store
) -> None:
    ann.post("/v1/auth/recover", json={"email": "ann@example.com"})
    token = re.search(r"#token=([\w-]+)", sent[0][2]).group(1)  # type: ignore[union-attr]
    with store._db(write=True) as db:
        db.execute("update password_resets set expires_at = '2000-01-01T00:00:00+00:00'")
    assert (
        ann.post("/v1/auth/reset", json={"token": token, "password": NEW_PASSWORD}).status_code
        == 400
    )


def test_mfa_enrolment_then_sign_in_needs_a_fresh_code(ann: TestClient, clock: list[float]) -> None:
    assert ann.get("/v1/auth/mfa").json() == {"enabled": False}
    enrolled = ann.post("/v1/auth/mfa/enroll").json()
    secret = enrolled["secret"]
    assert enrolled["uri"].startswith("otpauth://totp/")
    wrong = ann.post(
        "/v1/auth/mfa/confirm", json={"factor_id": enrolled["factor_id"], "code": "000000"}
    )
    assert wrong.status_code == 422
    good = totp.code(secret)
    confirm = ann.post(
        "/v1/auth/mfa/confirm", json={"factor_id": enrolled["factor_id"], "code": good}
    )
    assert confirm.status_code == 204
    assert ann.get("/v1/auth/mfa").json() == {"enabled": True}
    assert ann.get("/v1/projects").status_code == 200  # this session already proved the code

    client, answer = log_in()
    assert answer["mfa_required"] is True
    assert client.get("/v1/auth/me").status_code == 401
    assert client.get("/v1/projects").status_code == 401
    assert client.post("/v1/auth/mfa/verify", json={"code": "123456"}).status_code == 401
    replay = client.post("/v1/auth/mfa/verify", json={"code": good})
    assert replay.status_code == 401  # a code is good once
    clock[0] += 30
    fresh = client.post("/v1/auth/mfa/verify", json={"code": totp.code(secret)})
    assert fresh.status_code == 200, fresh.text
    assert client.get("/v1/projects").status_code == 200

    clock[0] += 30
    off = client.request("DELETE", "/v1/auth/mfa", json={"code": totp.code(secret)})
    assert off.status_code == 204
    assert log_in()[1]["mfa_required"] is False


def test_a_pending_session_cannot_enrol_or_switch_mfa_off(
    ann: TestClient, clock: list[float]
) -> None:
    enrolled = ann.post("/v1/auth/mfa/enroll").json()
    ann.post(
        "/v1/auth/mfa/confirm",
        json={"factor_id": enrolled["factor_id"], "code": totp.code(enrolled["secret"])},
    )
    client, _ = log_in()
    clock[0] += 30
    code = totp.code(enrolled["secret"])
    assert client.request("DELETE", "/v1/auth/mfa", json={"code": code}).status_code == 401
    assert client.post("/v1/auth/mfa/enroll").status_code == 401
