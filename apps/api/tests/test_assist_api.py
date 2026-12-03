"""Routes for the model tasks and the operations view. Covers FR-03, FR-10, FR-21 and NFR-15."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cloudforge.agent.api import get_llm
from cloudforge.assist import requirements
from cloudforge.llm.client import LLMClient
from cloudforge.llm.config import load_config
from cloudforge.main import app
from cloudforge.projects import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient
from scripted_model import FakeAnthropic, reply, text


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "assist.db")


@pytest.fixture
def fake() -> FakeAnthropic:
    return FakeAnthropic()


@pytest.fixture
def client(store: Store, fake: FakeAnthropic) -> Iterator[TestClient]:
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_llm] = lambda: LLMClient(load_config(), fake)
    yield TestClient(app)
    app.dependency_overrides.clear()


def project(client: TestClient) -> str:
    return str(client.post("/v1/projects", json={"name": "p"}).json()["id"])


def answer(data: dict[str, Any]) -> Any:
    return reply(text(json.dumps(data)), model="claude-sonnet-5-5")


def test_extract_returns_a_proposal_and_logs_the_call(
    client: TestClient, fake: FakeAnthropic, store: Store
) -> None:
    pid = project(client)
    body = {name: None for name in requirements.FIELDS} | {
        "rto_minutes": 30,
        "evidence": [{"field": "rto_minutes", "quote": "Restore within 30 minutes."}],
        "unplaced": [],
    }
    fake.replies.append(answer(body))
    found = client.post(
        f"/v1/projects/{pid}/requirements/extract", json={"text": "Restore within 30 minutes."}
    ).json()
    assert found["patch"] == {"rto_minutes": 30}
    assert client.get(f"/v1/projects/{pid}").json()["version"] == 1  # nothing applied
    calls = store.llm_calls(pid)
    assert [c["task"] for c in calls] == ["requirements_extract"]
    assert calls[0]["prompt_version"] == "requirements_extract.v1"


def test_critique_runs_once_per_version(
    client: TestClient, fake: FakeAnthropic, store: Store
) -> None:
    pid = project(client)
    client.post(
        f"/v1/projects/{pid}/ops",
        json={"base_version": 1, "ops": [{"op": "add_node", "kind": "static_site", "name": "D"}]},
    )
    fake.replies.append(reply(text('{"findings": []}'), model="claude-opus-5-5"))
    first = client.post(f"/v1/projects/{pid}/critique")
    second = client.post(f"/v1/projects/{pid}/critique")
    assert first.status_code == 200 and first.json() == second.json()
    assert len(fake.requests) == 1
    assert [c["task"] for c in store.llm_calls(pid)] == ["design_critic"]


def test_model_routes_respect_the_monthly_budget(client: TestClient, store: Store) -> None:
    pid = project(client)
    store.add_llm_call(pid, {"trace_id": "t", "task": "architect_turn", "model": "m",
                             "cost_usd": "999"})  # fmt: skip
    response = client.post(f"/v1/projects/{pid}/requirements/extract", json={"text": "x"})
    assert response.status_code == 429


def test_operations_view_is_for_operators_only(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    pid = project(client)
    store.add_llm_call(pid, {"trace_id": "t", "task": "architect_turn", "model": "m",
                             "cost_usd": "0.25"})  # fmt: skip
    monkeypatch.setenv("CLOUDFORGE_OPERATORS", "")
    assert client.get("/v1/ops/metrics").status_code == 403
    me = client.get("/v1/auth/me").json()["email"]
    monkeypatch.setenv("CLOUDFORGE_OPERATORS", f"someone@example.com, {me.upper()}")
    found = client.get("/v1/ops/metrics").json()
    assert found["calls"] == 1 and list(found["cost_usd_by_project"].values()) == ["0.25"]
