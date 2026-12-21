"""Sign-in, project members and roles (brief section 12). Covers FR-19 and NFR-11 locally.

Local accounts stand in for Supabase Auth; see DECISIONS.md. The database row security of the
Supabase schema is tested separately in supabase/tests.
"""

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cloudforge import auth, export_api
from cloudforge.generate.pipeline import StepResult
from cloudforge.main import app
from cloudforge.projects import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient

PASSWORD = "correct horse battery"
OPEN = {
    ("GET", "/health"),
    ("GET", "/v1/catalog"),
    ("GET", "/v1/ir/schema"),
    ("POST", "/v1/ir/normalize"),
    ("POST", "/v1/ir/validate"),
    ("GET", "/v1/chat/status"),
    ("POST", "/v1/auth/signup"),
    ("POST", "/v1/auth/login"),
    ("POST", "/v1/auth/logout"),
    ("POST", "/v1/auth/recover"),  # a forgotten password means no session
    ("POST", "/v1/auth/reset"),
    ("GET", "/v1/auth/options"),  # what a signed-out visitor is offered; no names
    ("GET", "/v1/github/callback"),  # checked by its state cookie instead
}


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "auth.db")


@pytest.fixture(autouse=True)
def real_sign_in(store: Store) -> Iterator[None]:
    app.dependency_overrides.clear()  # drop the stand-in user other tests use
    app.dependency_overrides[get_store] = lambda: store
    yield
    app.dependency_overrides.clear()


def person(email: str) -> TestClient:
    client = TestClient(app)
    response = client.post("/v1/auth/signup", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return client


def project(client: TestClient) -> str:
    return str(client.post("/v1/projects", json={"name": "p"}).json()["id"])


def add(owner: TestClient, project_id: str, email: str, role: str) -> Any:
    return owner.put(f"/v1/projects/{project_id}/members", json={"email": email, "role": role})


ADD = {"op": "add_node", "id": "jobs", "kind": "queue", "name": "Jobs"}
EDIT = {"base_version": 1, "ops": [ADD]}


def test_every_route_that_touches_data_requires_sign_in() -> None:
    anonymous = TestClient(app)
    checked = 0
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            if (method.upper(), path) in OPEN:
                continue
            url = path.replace("{project_id}", "x").replace("{version}", "1")
            url = url.replace("{job_id}", "x").replace("{user_id}", "x")
            response = anonymous.request(method, url, json={})
            assert response.status_code == 401, (method, path, response.status_code)
            checked += 1
    assert checked >= 15


def test_sign_up_sign_in_and_out(store: Store) -> None:
    client = person("Ada@Example.com")
    assert client.get("/v1/auth/me").json()["email"] == "ada@example.com"
    client.post("/v1/auth/logout")
    assert client.get("/v1/auth/me").status_code == 401
    login = {"email": "ada@example.com", "password": PASSWORD}
    assert client.post("/v1/auth/login", json=login).status_code == 200
    assert client.get("/v1/auth/me").status_code == 200


def test_the_session_cookie_is_protected() -> None:
    response = TestClient(app).post(
        "/v1/auth/signup", json={"email": "a@example.com", "password": PASSWORD}
    )
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_nothing_secret_is_stored_in_clear(store: Store) -> None:
    client = person("a@example.com")
    token = client.cookies[auth.COOKIE]
    db = sqlite3.connect(store.path)
    dump = "\n".join(db.iterdump())
    db.close()
    assert PASSWORD not in dump and token not in dump


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"email": "not-an-email", "password": PASSWORD}, 422),
        ({"email": "a@example.com", "password": "short"}, 422),
        ({"email": "taken@example.com", "password": PASSWORD}, 409),
    ],
)
def test_bad_sign_ups_are_refused(body: dict[str, str], status: int) -> None:
    person("taken@example.com")
    assert TestClient(app).post("/v1/auth/signup", json=body).status_code == status


def test_only_invited_people_can_sign_up_when_the_site_is_invite_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    person("early@example.com")
    monkeypatch.setenv("CLOUDFORGE_INVITE_ONLY", "1")

    def sign_up(email: str) -> int:
        body = {"email": email, "password": PASSWORD}
        return TestClient(app).post("/v1/auth/signup", json=body).status_code

    assert sign_up("ada@example.com") == 403  # no list yet: nobody, not everybody
    monkeypatch.setenv("CLOUDFORGE_INVITED", "Ada@example.com, bo@example.com")
    assert sign_up("ada@example.com") == 201 and sign_up("bo@example.com") == 201
    # A stranger cannot tell which addresses have accounts.
    assert sign_up("early@example.com") == sign_up("stranger@example.com") == 403
    login = {"email": "early@example.com", "password": PASSWORD}
    assert TestClient(app).post("/v1/auth/login", json=login).status_code == 200


def test_wrong_password_and_unknown_account_look_the_same() -> None:
    person("a@example.com")
    client = TestClient(app)
    wrong = client.post("/v1/auth/login", json={"email": "a@example.com", "password": "x" * 20})
    unknown = client.post("/v1/auth/login", json={"email": "b@example.com", "password": "x" * 20})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_sign_in_attempts_are_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLOUDFORGE_LOGINS_PER_HOUR", "3")
    person("a@example.com")
    client = TestClient(app)
    guess = {"email": "a@example.com", "password": "x" * 20}
    codes = [client.post("/v1/auth/login", json=guess).status_code for _ in range(4)]
    assert codes[-1] == 429


def test_an_expired_session_is_refused(store: Store) -> None:
    client = person("a@example.com")
    db = sqlite3.connect(store.path)
    db.execute("update sessions set expires_at = '2000-01-01T00:00:00+00:00'")
    db.commit()
    db.close()
    assert client.get("/v1/auth/me").status_code == 401


def test_another_persons_project_does_not_exist() -> None:
    owner, stranger = person("a@example.com"), person("b@example.com")
    pid = project(owner)
    assert stranger.get("/v1/projects").json() == []
    for method, url in [
        ("get", f"/v1/projects/{pid}"),
        ("get", f"/v1/projects/{pid}/versions"),
        ("get", f"/v1/projects/{pid}/audit"),
        ("get", f"/v1/projects/{pid}/chat"),
        ("get", f"/v1/projects/{pid}/members"),
        ("post", f"/v1/projects/{pid}/undo"),
        ("post", f"/v1/projects/{pid}/export"),
    ]:
        assert getattr(stranger, method)(url).status_code == 404, url
    assert stranger.post(f"/v1/projects/{pid}/ops", json=EDIT).status_code == 404


def test_roles(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export_api, "run_pipeline", lambda f, r, o=None: [StepResult("fmt", 0, "")])
    owner, editor, viewer = (person(f"{n}@example.com") for n in ("own", "ed", "view"))
    pid = project(owner)
    assert add(owner, pid, "ed@example.com", "editor").status_code == 200
    assert add(owner, pid, "view@example.com", "viewer").status_code == 200

    assert viewer.get(f"/v1/projects/{pid}").status_code == 200
    assert viewer.post(f"/v1/projects/{pid}/ops", json=EDIT).status_code == 403
    assert viewer.post(f"/v1/projects/{pid}/export").status_code == 403
    assert editor.post(f"/v1/projects/{pid}/ops", json=EDIT).status_code == 200
    assert add(editor, pid, "view@example.com", "owner").status_code == 403

    actors = {e["actor"] for e in owner.get(f"/v1/projects/{pid}/audit").json()}
    assert {"own@example.com", "ed@example.com"} <= actors


def test_an_export_belongs_to_its_project(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export_api, "run_pipeline", lambda f, r, o=None: [StepResult("fmt", 0, "")])
    owner, stranger = person("a@example.com"), person("b@example.com")
    ir = json.loads((Path(__file__).parent / "golden" / "serverless_api.json").read_text("utf-8"))
    pid = owner.post("/v1/projects", json={"name": "p", "ir": ir}).json()["id"]
    job = owner.post(f"/v1/projects/{pid}/export").json()["id"]
    assert owner.get(f"/v1/exports/{job}").status_code == 200
    assert stranger.get(f"/v1/exports/{job}").status_code == 404
    assert stranger.get(f"/v1/exports/{job}/download").status_code == 404


def test_a_project_keeps_at_least_one_owner() -> None:
    owner = person("a@example.com")
    pid = project(owner)
    me = owner.get("/v1/auth/me").json()["id"]
    assert add(owner, pid, "a@example.com", "viewer").status_code == 409
    assert owner.delete(f"/v1/projects/{pid}/members/{me}").status_code == 409
    assert add(owner, pid, "nobody@example.com", "editor").status_code == 404


def test_a_removed_member_loses_access() -> None:
    owner, other = person("a@example.com"), person("b@example.com")
    pid = project(owner)
    add(owner, pid, "b@example.com", "editor")
    other_id = other.get("/v1/auth/me").json()["id"]
    assert owner.delete(f"/v1/projects/{pid}/members/{other_id}").status_code == 204
    assert other.get(f"/v1/projects/{pid}").status_code == 404


def test_projects_made_before_sign_in_go_to_the_first_account(store: Store) -> None:
    from cloudforge.projects import _blank

    old = store.create("old", _blank("old"))
    first, second = person("a@example.com"), person("b@example.com")
    assert [p["id"] for p in first.get("/v1/projects").json()] == [old.id]
    assert second.get("/v1/projects").json() == []


def test_the_sign_in_page_learns_how_accounts_are_made(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Public, so a signed-out visitor sees the right links (invite-only Google Cloud site)."""
    for name in ("CLOUDFORGE_INVITE_ONLY", "CLOUDFORGE_SMTP_HOST", "CLOUDFORGE_MAIL"):
        monkeypatch.delenv(name, raising=False)
    client = TestClient(app)
    assert client.get("/v1/auth/options").json() == {
        "invite_only": False,
        "password_reset": False,
    }
    monkeypatch.setenv("CLOUDFORGE_INVITE_ONLY", "1")
    monkeypatch.setenv("CLOUDFORGE_SMTP_HOST", "smtp.example.com")
    assert client.get("/v1/auth/options").json() == {"invite_only": True, "password_reset": True}
