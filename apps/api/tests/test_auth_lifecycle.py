"""Security audit fixes for session lifecycle, sign-in limits and the audit log's actor."""

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from cloudforge import mail, ratelimit, totp
from cloudforge.auth import _token_hash, hash_password
from cloudforge.main import app
from cloudforge.postgres import TABLES, PostgresStore
from cloudforge.projects import get_store
from cloudforge.store import Store
from cloudforge.supabase import Session, SupabaseStore
from fastapi.testclient import TestClient

PASSWORD = "correct horse battery"
URL = os.environ.get("CLOUDFORGE_TEST_DATABASE_URL", "")
needs_postgres = pytest.mark.skipif(not URL, reason="CLOUDFORGE_TEST_DATABASE_URL is not set")


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "lifecycle.db")


@pytest.fixture(autouse=True)
def real_sign_in(store: Store) -> Iterator[None]:
    app.dependency_overrides.clear()
    app.dependency_overrides[get_store] = lambda: store
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLOUDFORGE_LOGINS_PER_HOUR", "3")
    ratelimit.limiter.clear()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    now = [1_800_000_000.0]
    monkeypatch.setattr(totp, "_now", lambda: now[0])
    return now


def from_address(address: str) -> TestClient:
    return TestClient(app, client=(address, 50000))


def person(email: str, address: str = "198.51.100.1") -> TestClient:
    client = from_address(address)
    response = client.post("/v1/auth/signup", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return client


def log_in(client: TestClient, email: str = "ann@example.com") -> dict[str, Any]:
    found = client.post("/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert found.status_code == 200, found.text
    answer: dict[str, Any] = found.json()
    return answer


def with_mfa(clock: list[float]) -> tuple[TestClient, str]:
    """Ann, signed in with a confirmed factor; returns her client and the TOTP secret."""
    ann = person("ann@example.com")
    secret = ann.post("/v1/auth/mfa/enroll").json()["secret"]
    confirmed = ann.post(
        "/v1/auth/mfa/confirm", json={"factor_id": "totp", "code": totp.code(secret)}
    )
    assert confirmed.status_code == 204, confirmed.text
    clock[0] += 30
    return ann, secret


# -- X-5a7ad4a0ce: refresh grants are rate limited ------------------------------------------


class FakeRefresh:
    def __init__(self) -> None:
        self.refreshed = 0

    def user(self, token: str) -> dict[str, Any] | None:
        return None

    def refresh(self, refresh_token: str) -> Session | None:
        self.refreshed += 1
        return None


def test_a_made_up_refresh_cookie_cannot_spend_the_supabase_quota(limit: None) -> None:
    auth = FakeRefresh()
    fake = object.__new__(SupabaseStore)
    fake.auth = auth  # type: ignore[assignment]
    app.dependency_overrides[get_store] = lambda: fake
    client = from_address("203.0.113.9")
    codes = []
    for n in range(4):
        client.cookies.set("cf_refresh", f"random-{n}")
        codes.append(client.get("/v1/auth/me").status_code)
    assert codes == [401, 401, 401, 429]
    assert auth.refreshed == 3


# -- X-f75d2eead0: per-address limits that do not depend on the email -----------------------


def test_sign_in_from_one_address_is_limited_across_emails(limit: None) -> None:
    client = from_address("203.0.113.7")
    codes = [
        client.post(
            "/v1/auth/login", json={"email": f"n{n}@example.com", "password": PASSWORD}
        ).status_code
        for n in range(4)
    ]
    assert codes == [401, 401, 401, 429]


def test_reset_mail_from_one_address_is_limited_across_emails(
    limit: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mail, "send", lambda to, subject, body: None)
    client = from_address("203.0.113.7")
    codes = [
        client.post("/v1/auth/recover", json={"email": f"n{n}@example.com"}).status_code
        for n in range(4)
    ]
    assert codes == [202, 202, 202, 429]


# -- X-8e7b2b9663: MFA attempts are limited per address and account -------------------------


def test_wrong_codes_from_elsewhere_do_not_block_the_owners_mfa(
    limit: None, clock: list[float]
) -> None:
    _, secret = with_mfa(clock)
    attacker = from_address("203.0.113.66")
    log_in(attacker)
    codes = [
        attacker.post("/v1/auth/mfa/verify", json={"code": "000000"}).status_code for _ in range(4)
    ]
    assert codes == [401, 401, 401, 429]
    owner = from_address("198.51.100.1")
    log_in(owner)
    verified = owner.post("/v1/auth/mfa/verify", json={"code": totp.code(secret)})
    assert verified.status_code == 200, verified.text


# -- X-56eddedf7c / X-025a9417f5: no session from a password a reset replaced ---------------


def test_a_login_that_read_the_old_password_gets_no_session_after_a_reset(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    person("ann@example.com")
    read = store.user_by_email

    def stale_then_reset(email: str) -> dict[str, Any] | None:
        row = read(email)  # the login checks this hash...
        if row:  # ...while a reset finishes before its session is written
            store.reset_password(row["id"], hash_password("a different long passphrase"))
        return row

    monkeypatch.setattr(store, "user_by_email", stale_then_reset)
    late = from_address("203.0.113.5")
    answer = late.post("/v1/auth/login", json={"email": "ann@example.com", "password": PASSWORD})
    assert answer.status_code == 401
    assert late.get("/v1/auth/me").status_code == 401


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=needs_postgres)])
def any_store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Store]:
    if request.param == "sqlite":
        yield Store(tmp_path / "any.db")
        return
    with psycopg.connect(URL) as db:
        for table in (*TABLES, "copied_file"):
            db.execute(f"drop table if exists {table} cascade".encode())
    made = PostgresStore(URL, pool_size=2)
    yield made
    made.close()


def test_a_session_is_added_only_for_the_password_still_in_place(any_store: Store) -> None:
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    user = any_store.add_user("a@example.com", "old")
    assert any_store.add_session("before", user, future, password_hash="old") is True
    any_store.reset_password(user, "new")
    assert any_store.session_user("before") is None  # the reset ended it
    assert any_store.add_session("after", user, future, password_hash="old") is False
    assert any_store.session_user("after") is None
    assert any_store.add_session("now", user, future, password_hash="new") is True


def test_rotating_a_session_replaces_it(any_store: Store) -> None:
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    user = any_store.add_user("a@example.com", "h")
    any_store.add_session("old", user, future, password_hash="h")
    assert any_store.rotate_session("old", "new", future, "aal2") is True
    assert any_store.session_user("old") is None
    found = any_store.session_user("new")
    assert found and found["aal"] == "aal2" and found["id"] == user
    assert any_store.rotate_session("old", "again", future, "aal2") is False  # ended already
    assert any_store.session_user("again") is None


# -- X-ffab5de08f: the audit log records the user id ----------------------------------------


def test_the_audit_log_keeps_the_user_id_and_forgets_a_deleted_accounts_email(
    store: Store,
) -> None:
    ann = person("ann@example.com")
    bob = person("bob@example.com")
    pid = ann.post("/v1/projects", json={"name": "p"}).json()["id"]
    added = ann.put(
        f"/v1/projects/{pid}/members", json={"email": "bob@example.com", "role": "owner"}
    )
    assert added.status_code == 200, added.text
    ann_id = ann.get("/v1/auth/me").json()["id"]
    with store._db() as db:
        stored = {r["actor"] for r in db.execute("select actor from audit_log")}
    assert stored == {ann_id}
    assert {e["actor"] for e in bob.get(f"/v1/projects/{pid}/audit").json()} == {"ann@example.com"}
    store.delete_user(ann_id)
    log = bob.get(f"/v1/projects/{pid}/audit").json()
    assert log and {e["actor"] for e in log} == {None}
    assert set(log[0]) == {"actor", "action", "detail", "at"}  # the shape the web app reads


# -- X-81e9a0ee3a: passing MFA starts a new session -----------------------------------------


def test_verifying_the_second_factor_rotates_the_session(store: Store, clock: list[float]) -> None:
    _, secret = with_mfa(clock)
    client = from_address("198.51.100.2")
    log_in(client)
    before = client.cookies.get("cf_session")
    assert client.post("/v1/auth/mfa/verify", json={"code": totp.code(secret)}).status_code == 200
    after = client.cookies.get("cf_session")
    assert before and after and before != after
    assert store.session_user(_token_hash(before)) is None
    assert client.get("/v1/auth/me").status_code == 200


def test_confirming_enrolment_rotates_the_session(store: Store, clock: list[float]) -> None:
    ann = person("ann@example.com")
    before = ann.cookies.get("cf_session")
    secret = ann.post("/v1/auth/mfa/enroll").json()["secret"]
    confirmed = ann.post(
        "/v1/auth/mfa/confirm", json={"factor_id": "totp", "code": totp.code(secret)}
    )
    assert confirmed.status_code == 204
    after = ann.cookies.get("cf_session")
    assert before and after and before != after
    assert store.session_user(_token_hash(before)) is None
    assert ann.get("/v1/projects").status_code == 200
