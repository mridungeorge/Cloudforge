"""AI projects through the API (AFR-01, AFR-02; AI brief phase A0 done-when)."""

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cloudforge.ai.models import AiIR
from cloudforge.ai.schema import ai_ir_json_schema
from cloudforge.main import app
from cloudforge.projects_store import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from .conftest import ROOT, read_fixture

client = TestClient(app)


@pytest.fixture(autouse=True)
def store(tmp_path: Path) -> Iterator[Store]:
    made = Store(tmp_path / "test.db")
    app.dependency_overrides[get_store] = lambda: made
    yield made
    del app.dependency_overrides[get_store]


@pytest.fixture
def rag() -> dict[str, Any]:
    return copy.deepcopy(read_fixture("ai/rag_chatbot.json"))


def test_ai_ir_round_trips_through_api_and_schema(rag: dict[str, Any]) -> None:
    schema = client.get("/v1/ai/ir/schema").json()
    returned = client.post("/v1/ai/ir/normalize", json=rag)
    assert returned.status_code == 200
    Draft202012Validator(schema).validate(returned.json())
    again = client.post("/v1/ai/ir/normalize", json=returned.json())
    assert again.json() == returned.json()
    assert returned.json() == json.loads(AiIR.model_validate(rag).model_dump_json())


def test_committed_schema_is_current() -> None:
    committed = ROOT / "apps" / "web" / "schema" / "ai-ir.schema.json"
    assert json.loads(committed.read_text(encoding="utf-8")) == ai_ir_json_schema(), (
        "run: python tasks.py schemas"
    )


def test_catalog_lists_the_ai_kinds() -> None:
    body = client.get("/v1/ai/catalog").json()
    assert len(body["kinds"]) == 26
    assert body["version"]


def test_a_project_is_cloud_or_ai_for_good(rag: dict[str, Any], three_tier: dict[str, Any]) -> None:
    ai = client.post("/v1/ai/projects", json={"name": "Assistant", "ir": rag}).json()
    cloud = client.post("/v1/projects", json={"name": "Shop", "ir": three_tier}).json()
    assert ai["ir"]["domain"] == "ai" and ai["version"] == 1

    listed = {p["id"]: p["domain"] for p in client.get("/v1/projects").json()}
    assert listed == {ai["id"]: "ai", cloud["id"]: "cloud"}

    # Each domain's routes answer only for their own projects.
    assert client.get(f"/v1/projects/{ai['id']}").status_code == 404
    assert client.get(f"/v1/ai/projects/{cloud['id']}").status_code == 404
    assert client.post(f"/v1/projects/{ai['id']}/undo").status_code == 404
    edit = {"base_version": 1, "ops": [{"op": "remove_node", "id": "rank"}]}
    assert client.post(f"/v1/projects/{ai['id']}/ops", json=edit).status_code in (404, 422)
    assert client.get(f"/v1/ai/projects/{ai['id']}").json()["version"] == 1


def test_a_blank_ai_project_can_be_created() -> None:
    made = client.post("/v1/ai/projects", json={"name": "Blank"})
    assert made.status_code == 201
    assert made.json()["ir"]["nodes"] == []


def test_edit_undo_redo(rag: dict[str, Any]) -> None:
    project = client.post("/v1/ai/projects", json={"name": "Assistant", "ir": rag}).json()
    url = f"/v1/ai/projects/{project['id']}"
    edit = {
        "base_version": 1,
        "ops": [{"op": "update_node", "id": "answer", "props": {"tier": "fast"}}],
    }
    after = client.post(f"{url}/ops", json=edit).json()
    assert after["version"] == 2 and after["can_undo"]
    answer = next(n for n in after["ir"]["nodes"] if n["id"] == "answer")
    assert answer["props"]["tier"] == "fast"

    assert client.post(f"{url}/ops", json=edit).status_code == 409  # stale base version
    undone = client.post(f"{url}/undo").json()
    assert undone["version"] == 1 and undone["can_redo"]
    assert client.post(f"{url}/redo").json()["version"] == 2
    versions = client.get(f"/v1/projects/{project['id']}/versions").json()
    assert [v["version"] for v in versions] == [1, 2]


def test_a_bad_edit_is_refused_with_its_reason(rag: dict[str, Any]) -> None:
    project = client.post("/v1/ai/projects", json={"name": "Assistant", "ir": rag}).json()
    edit = {"base_version": 1, "ops": [{"op": "connect", "from": "vectors", "to": "answer"}]}
    refused = client.post(f"/v1/ai/projects/{project['id']}/ops", json=edit)
    assert refused.status_code == 422
    assert refused.json()["detail"]["issues"][0]["code"] == "connection_not_allowed"


def test_an_invalid_design_cannot_be_created(rag: dict[str, Any]) -> None:
    rag["nodes"].append({"id": "x", "kind": "blockchain", "name": "X"})
    assert client.post("/v1/ai/projects", json={"name": "Bad", "ir": rag}).status_code == 422
