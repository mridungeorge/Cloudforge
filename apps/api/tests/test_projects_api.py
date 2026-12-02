"""Projects, immutable versions, undo and redo, layouts. Covers FR-05, FR-06."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cloudforge.main import app, get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "test.db")


@pytest.fixture
def client(store: Store) -> Iterator[TestClient]:
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app)
    app.dependency_overrides.clear()


def create(client: TestClient, name: str = "shop") -> dict[str, Any]:
    response = client.post("/v1/projects", json={"name": name})
    assert response.status_code == 201
    body: dict[str, Any] = response.json()
    return body


def edit(client: TestClient, project: str, base: int, *ops: dict[str, Any]) -> Any:
    return client.post(f"/v1/projects/{project}/ops", json={"base_version": base, "ops": list(ops)})


NET = {"op": "add_node", "kind": "network", "name": "Net", "id": "net"}


def test_new_project_starts_empty(client: TestClient) -> None:
    state = create(client)
    assert state["version"] == 1
    assert state["ir"]["nodes"] == []
    assert (state["can_undo"], state["can_redo"]) == (False, False)
    listed = client.get("/v1/projects").json()
    assert [p["id"] for p in listed] == [state["id"]]


def test_edit_undo_redo(client: TestClient) -> None:
    pid = create(client)["id"]
    second = edit(client, pid, 1, NET).json()
    assert (second["version"], second["can_undo"]) == (2, True)

    undone = client.post(f"/v1/projects/{pid}/undo").json()
    assert (undone["version"], undone["ir"]["nodes"], undone["can_redo"]) == (1, [], True)
    redone = client.post(f"/v1/projects/{pid}/redo").json()
    assert redone["ir"] == second["ir"]


def test_editing_after_undo_branches_and_keeps_history(client: TestClient) -> None:
    pid = create(client)["id"]
    edit(client, pid, 1, NET)
    client.post(f"/v1/projects/{pid}/undo")
    third = edit(client, pid, 1, NET | {"id": "other"}).json()
    assert third["version"] == 3
    versions = client.get(f"/v1/projects/{pid}/versions").json()
    assert [(v["version"], v["parent"]) for v in versions] == [(1, None), (2, 1), (3, 1)]
    client.post(f"/v1/projects/{pid}/undo")
    assert client.post(f"/v1/projects/{pid}/redo").json()["version"] == 3


def test_stale_base_version_conflicts(client: TestClient) -> None:
    pid = create(client)["id"]
    edit(client, pid, 1, NET)
    assert edit(client, pid, 1, NET | {"id": "late"}).status_code == 409


def test_refused_op_creates_no_version(client: TestClient) -> None:
    pid = create(client)["id"]
    response = edit(client, pid, 1, NET, {"op": "add_node", "kind": "vm_group", "name": "x"})
    assert response.status_code == 422
    assert response.json()["detail"]["issues"][0]["code"] == "parent_not_allowed"
    assert client.get(f"/v1/projects/{pid}").json()["version"] == 1


def test_layout_is_kept_outside_the_ir(client: TestClient, store: Store, tmp_path: Path) -> None:
    pid = create(client)["id"]
    state = edit(client, pid, 1, NET).json()
    layout = {"net": {"x": 12.5, "y": 40, "width": 600, "height": 400}}
    assert client.put(f"/v1/projects/{pid}/versions/2/layout", json=layout).status_code == 204

    reloaded = TestClient(app).get(f"/v1/projects/{pid}").json()
    assert reloaded["ir"] == state["ir"]
    assert reloaded["layout"] == layout
    # A new version inherits the positions of its parent.
    assert edit(client, pid, 2, NET | {"id": "n2"}).json()["layout"] == layout


def test_documents_cannot_be_rewritten(client: TestClient, tmp_path: Path) -> None:
    create(client)
    with sqlite3.connect(tmp_path / "test.db") as db, pytest.raises(sqlite3.IntegrityError):
        db.execute("update versions set document = '{}'")


def test_unknown_project_is_404(client: TestClient) -> None:
    assert client.get("/v1/projects/nope").status_code == 404
    assert client.post("/v1/projects/nope/undo").status_code == 404
