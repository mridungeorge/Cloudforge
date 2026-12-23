"""Comments, and approval of an exact version before export (Decision 254)."""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from cloudforge import auth
from cloudforge.main import app
from cloudforge.projects_store import get_store
from cloudforge.store import Store, actor
from fastapi import Request
from fastapi.testclient import TestClient

ADD = {"op": "add_node", "kind": "queue", "name": "Jobs"}


@pytest.fixture
def people(tmp_path: Path) -> Iterator[Callable[[str], TestClient]]:
    """A client for each named person, over one store."""
    store = Store(tmp_path / "team.db")
    ids = {n: store.add_user(f"{n}@example.com", "h") for n in ("ann", "bob", "vic", "eve")}

    async def who(request: Request) -> auth.User:
        name = request.headers["x-person"]
        actor.set(ids[name])
        return auth.User(id=ids[name], email=f"{name}@example.com")

    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[auth.current_user] = who
    yield lambda name: TestClient(app, headers={"x-person": name})
    app.dependency_overrides.clear()


@pytest.fixture
def pid(people: Callable[[str], TestClient]) -> str:
    ann = people("ann")
    made = str(
        ann.post("/v1/projects", json={"name": "p", "template": "serverless_api"}).json()["id"]
    )
    for name, role in (("bob", "editor"), ("vic", "viewer")):
        body = {"email": f"{name}@example.com", "role": role}
        assert ann.put(f"/v1/projects/{made}/members", json=body).status_code < 300
    return made


def test_anyone_who_can_see_it_can_comment(people: Callable[[str], TestClient], pid: str) -> None:
    url = f"/v1/projects/{pid}/comments"
    reply = people("vic").post(url, json={"text": " Is this enough? ", "node_id": "handler"})
    assert reply.status_code == 201
    [comment] = reply.json()
    assert (comment["author"], comment["text"]) == ("vic@example.com", "Is this enough?")
    assert people("eve").get(url).status_code == 404
    assert people("eve").post(url, json={"text": "hi"}).status_code == 404
    assert people("ann").post(url, json={"text": "x", "node_id": "nope"}).status_code == 422
    assert people("ann").post(url, json={"text": "  "}).status_code == 422
    done = f"{url}/{comment['id']}"
    assert people("vic").put(done, json={"resolved": True}).status_code == 403
    assert people("bob").put(done, json={"resolved": True}).json()[0]["resolved"] is True


def test_an_export_waits_for_someone_elses_approval_of_that_version(
    people: Callable[[str], TestClient], pid: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cloudforge import export_api

    monkeypatch.setattr(export_api, "run_pipeline", lambda *a, **k: [])
    ann, bob, vic = people("ann"), people("bob"), people("vic")
    url = f"/v1/projects/{pid}"
    assert bob.put(f"{url}/approval", json={"required": True}).status_code == 403  # owners only
    assert ann.put(f"{url}/approval", json={"required": True}).json()["required"] is True
    blocked = ann.post(f"{url}/export")
    assert blocked.status_code == 409 and "needs an approval" in blocked.json()["detail"]

    assert ann.post(f"{url}/approval", json={"version": 1}).status_code == 403  # her own work
    assert vic.post(f"{url}/approval", json={"version": 1}).status_code == 403  # a viewer
    assert bob.post(f"{url}/approval", json={"version": 9}).status_code == 409
    approved = bob.post(f"{url}/approval", json={"version": 1}).json()
    assert approved["approved_by"] == ["bob@example.com"]
    assert ann.post(f"{url}/export").status_code == 202

    bob.post(f"{url}/ops", json={"base_version": 1, "ops": [ADD]})
    assert ann.post(f"{url}/export").status_code == 409  # the change needs a new approval
    assert bob.post(f"{url}/approval", json={"version": 2}).status_code == 403
    assert ann.post(f"{url}/approval", json={"version": 2}).status_code == 200


def test_the_rule_needs_a_second_person(people: Callable[[str], TestClient]) -> None:
    eve = people("eve")
    alone = eve.post("/v1/projects", json={"name": "solo"}).json()["id"]
    reply = eve.put(f"/v1/projects/{alone}/approval", json={"required": True})
    assert reply.status_code == 409 and "another member" in reply.json()["detail"]


def test_an_ai_design_is_reviewed_and_approved_the_same_way(
    people: Callable[[str], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The approval rule was not checked when an AI starter project was exported (Decision 259)."""
    from cloudforge.ai import pipeline

    monkeypatch.setattr(pipeline, "run_ai_pipeline", lambda *a, **k: [])
    ann, bob = people("ann"), people("bob")
    pid = ann.post("/v1/ai/projects", json={"name": "ai"}).json()["id"]
    url = f"/v1/projects/{pid}"
    body = {"email": "bob@example.com", "role": "editor"}
    assert ann.put(f"{url}/members", json=body).status_code < 300
    edit = {"op": "add_node", "id": "m", "kind": "chat_model", "name": "Model"}
    made = ann.post(f"/v1/ai/projects/{pid}/ops", json={"base_version": 1, "ops": [edit]})
    assert made.json()["version"] == 2
    assert ann.post(f"{url}/comments", json={"text": "ok?", "node_id": "m"}).status_code == 201
    assert ann.post(f"{url}/comments", json={"text": "?", "node_id": "zz"}).status_code == 422

    assert ann.put(f"{url}/approval", json={"required": True}).json()["version"] == 2
    export = f"/v1/ai/projects/{pid}/export"
    refused = ann.post(export)
    assert refused.status_code == 409 and "needs an approval" in refused.json()["detail"]
    assert ann.post(f"{url}/approval", json={"version": 2}).status_code == 403
    assert bob.post(f"{url}/approval", json={"version": 2}).status_code == 200
    assert "needs an approval" not in ann.post(export).text
