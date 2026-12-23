"""Customer data per project: export, delete and retention (brief section 20). Covers NFR-16."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cloudforge import project_data_api
from cloudforge.main import app
from cloudforge.projects import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient

GOLDEN = Path(__file__).parent / "golden"


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    saved = Store(tmp_path / "data.db")
    app.dependency_overrides[get_store] = lambda: saved
    yield saved
    app.dependency_overrides.pop(get_store, None)


def new_project(client: TestClient, name: str = "shop") -> str:
    ir = json.loads((GOLDEN / "three_tier.json").read_text("utf-8"))
    return str(client.post("/v1/projects", json={"name": name, "ir": ir}).json()["id"])


def test_an_owner_exports_everything_the_project_holds(store: Store) -> None:
    client = TestClient(app)
    project = new_project(client)
    store.add_message(project, "user", "make it cheaper", "t1", 1, 1)
    answer = client.get(f"/v1/projects/{project}/data")
    assert answer.status_code == 200
    assert "attachment" in answer.headers["content-disposition"]
    body = answer.json()
    assert body["project"]["id"] == project
    assert body["versions"][0]["design"]["project"]["name"]
    assert [m["text"] for m in body["chat"]] == ["make it cheaper"]
    for key in ("model_calls", "lab_evidence", "audit_log", "members", "retention_days"):
        assert key in body


def test_deleting_needs_the_name_and_keeps_the_audit_row(store: Store) -> None:
    client = TestClient(app)
    project = new_project(client, "shop")
    wrong = client.request("DELETE", f"/v1/projects/{project}", json={"confirm_name": "other"})
    assert wrong.status_code == 422
    done = client.request("DELETE", f"/v1/projects/{project}", json={"confirm_name": "shop"})
    assert done.status_code == 204
    assert client.get(f"/v1/projects/{project}").status_code in (403, 404)
    with store._db() as db:  # the audit log is append-only and outlives the project
        actions = [
            r[0]
            for r in db.execute("select action from audit_log where project_id = ?", (project,))
        ]
    assert "project.deleted" in actions


def test_a_viewer_cannot_export_or_delete(store: Store) -> None:
    client = TestClient(app)
    project = new_project(client)
    me = store.user_by_email("tester@example.com")
    assert me is not None
    other = store.add_user("owner@example.com", "unused$00")
    store.set_member(project, other, "owner")
    store.set_member(project, me["id"], "viewer")
    assert client.get(f"/v1/projects/{project}/data").status_code == 403
    gone = client.request("DELETE", f"/v1/projects/{project}", json={"confirm_name": "shop"})
    assert gone.status_code == 403


def test_retention_removes_old_chat_and_call_logs_only(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(app)
    project = new_project(client)
    store.add_message(project, "user", "old", "t1", 1, 1)
    store.add_message(project, "user", "new", "t2", 1, 1)
    with store._db(write=True) as db:  # age the first message
        old = (datetime.now(UTC) - timedelta(days=400)).isoformat()
        db.execute("update chat_messages set created_at = ? where text = 'old'", (old,))
    monkeypatch.setenv("CLOUDFORGE_RETAIN_CHAT_DAYS", "365")
    removed = store.purge(*project_data_api.cutoffs())
    assert removed["chat_messages"] == 1
    assert [m["text"] for m in store.messages(project)] == ["new"]
    assert store.get(project).ir.nodes  # the design itself is kept


def test_retention_must_be_at_least_a_day(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLOUDFORGE_RETAIN_CALL_DAYS", "0")
    with pytest.raises(ValueError):
        project_data_api.cutoffs()


def test_an_owner_exports_and_deletes_an_ai_design_too(store: Store) -> None:
    """AI designs share the owner routes under /v1/projects (Decision 259)."""
    client = TestClient(app)
    made = client.post("/v1/ai/projects", json={"name": "help desk"})
    assert made.status_code in (200, 201), made.text
    project = made.json()["id"]
    exported = client.get(f"/v1/projects/{project}/data")
    assert exported.status_code == 200, exported.text
    assert exported.json()["project"]["name"] == "help desk"
    assert exported.json()["versions"][0]["design"]
    done = client.request("DELETE", f"/v1/projects/{project}", json={"confirm_name": "help desk"})
    assert done.status_code == 204, done.text
    assert client.get(f"/v1/ai/projects/{project}").status_code in (403, 404)
