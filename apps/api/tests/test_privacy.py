"""Per-person data export and account deletion (brief section 19). Covers NFR-16."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from cloudforge.main import app
from cloudforge.projects import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "privacy.db")


@pytest.fixture
def people(store: Store) -> Iterator[tuple[TestClient, TestClient]]:
    """Two real accounts, each with its own signed-in client."""
    app.dependency_overrides.clear()  # use real sign-in for this module
    app.dependency_overrides[get_store] = lambda: store
    clients = []
    for email in ("ann@example.com", "bob@example.com"):
        client = TestClient(app)
        found = client.post(
            "/v1/auth/signup", json={"email": email, "password": "correct horse battery"}
        )
        assert found.status_code == 201, found.text
        clients.append(client)
    yield clients[0], clients[1]
    app.dependency_overrides.clear()


def test_export_holds_everything_about_my_projects(people: tuple[TestClient, TestClient]) -> None:
    ann, _ = people
    pid = ann.post("/v1/projects", json={"name": "Mine"}).json()["id"]
    found = ann.get("/v1/auth/me/export")
    assert found.status_code == 200
    assert "attachment" in found.headers["content-disposition"]
    data = found.json()
    assert data["account"]["email"] == "ann@example.com"
    [project] = data["projects"]
    assert project["id"] == pid and project["role"] == "owner"
    assert project["versions"] and project["design"]["schema_version"]
    assert "chat" in project and "members" in project
    assert "password_hash" not in found.text


def test_export_includes_ai_projects(people: tuple[TestClient, TestClient]) -> None:
    """Being added to an AI project broke the export with a 500 (security audit X-d7587e87e9)."""
    ann, _ = people
    pid = ann.post("/v1/ai/projects", json={"name": "Assistant"}).json()["id"]
    found = ann.get("/v1/auth/me/export")
    assert found.status_code == 200, found.text
    [project] = found.json()["projects"]
    assert project["id"] == pid and project["domain"] == "ai"


def test_deleting_my_account_removes_my_projects_and_keeps_shared_ones(
    people: tuple[TestClient, TestClient], store: Store
) -> None:
    ann, bob = people
    mine = ann.post("/v1/projects", json={"name": "Only mine"}).json()["id"]
    shared = ann.post("/v1/projects", json={"name": "Shared"}).json()["id"]
    ann.put(f"/v1/projects/{shared}/members", json={"email": "bob@example.com", "role": "owner"})
    bobs = bob.post("/v1/projects", json={"name": "Bob's"}).json()["id"]
    ann_id = ann.get("/v1/auth/me").json()["id"]
    bob.put(f"/v1/projects/{bobs}/members", json={"email": "ann@example.com", "role": "viewer"})

    refused = ann.request("DELETE", "/v1/auth/me", json={"confirm_email": "wrong@example.com"})
    assert refused.status_code == 422
    gone = ann.request("DELETE", "/v1/auth/me", json={"confirm_email": "ann@example.com"})
    assert gone.status_code == 204

    assert ann.get("/v1/auth/me").status_code == 401  # signed out
    assert bob.get(f"/v1/projects/{shared}").status_code == 200  # another owner keeps it
    assert bob.get(f"/v1/projects/{bobs}").status_code == 200
    assert all(m["user_id"] != ann_id for m in store.members(bobs))
    assert store.user_by_email("ann@example.com") is None
    with pytest.raises(Exception):  # noqa: B017 - NotFound
        store.get(mine)
    again = TestClient(app).post(
        "/v1/auth/login", json={"email": "ann@example.com", "password": "correct horse battery"}
    )
    assert again.status_code == 401
