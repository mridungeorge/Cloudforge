"""Streaming chat over the API with a scripted model. Covers FR-02 and the turn budgets."""

import json
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from cloudforge.agent.api import get_llm
from cloudforge.llm.client import LLMClient
from cloudforge.llm.config import load_config
from cloudforge.main import app
from cloudforge.projects import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient
from scripted_model import FakeAnthropic, reply, text, tool_use


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "chat.db")


@pytest.fixture
def fake() -> FakeAnthropic:
    return FakeAnthropic(route="design_question")


@pytest.fixture
def client(store: Store, fake: FakeAnthropic) -> Iterator[TestClient]:
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_llm] = lambda: LLMClient(load_config(), fake)
    yield TestClient(app)
    app.dependency_overrides.clear()


def events(response: Any) -> list[dict[str, Any]]:
    return [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


def project(client: TestClient) -> str:
    return str(client.post("/v1/projects", json={"name": "p"}).json()["id"])


def test_a_turn_saves_one_version_and_the_history(
    client: TestClient, fake: FakeAnthropic, store: Store
) -> None:
    pid = project(client)
    fake.replies += [
        reply(tool_use("ir_apply_pattern", {"pattern_id": "static_site", "params": []})),
        reply(text("Added a static site.")),
    ]
    response = client.post(f"/v1/projects/{pid}/chat", json={"message": "a docs site"})
    assert response.headers["content-type"].startswith("text/event-stream")
    done = events(response)[-1]
    assert done["type"] == "done"
    assert (done["version_before"], done["version_after"]) == (1, 2)
    assert "added site (static_site)" in done["changes"]
    assert client.get(f"/v1/projects/{pid}").json()["version"] == 2
    history = client.get(f"/v1/projects/{pid}/chat").json()
    assert [m["author"] for m in history] == ["user", "assistant"]
    assert history[1]["text"] == "Added a static site."
    calls = store.llm_calls(pid)
    assert [c["task"] for c in calls] == ["intent_router", "architect_turn", "architect_turn"]
    assert calls[0]["prompt_version"] == "intent_router.v1"
    assert calls[1]["prompt_version"] == "architect_turn.v1"
    assert (calls[1]["ir_version_before"], calls[1]["ir_version_after"]) == (1, 2)
    assert len({c["trace_id"] for c in calls}) == 1
    # The user can reject the change.
    assert client.post(f"/v1/projects/{pid}/undo").json()["ir"]["nodes"] == []


def test_the_next_turn_sees_the_history(client: TestClient, fake: FakeAnthropic) -> None:
    pid = project(client)
    fake.replies += [reply(text("What does it do?")), reply(text("Thanks."))]
    client.post(f"/v1/projects/{pid}/chat", json={"message": "hello"})
    client.post(f"/v1/projects/{pid}/chat", json={"message": "it sells shoes"})
    sent = fake.requests[1]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]
    assert sent[1]["content"] == "What does it do?"


def test_a_canvas_edit_during_the_turn_is_kept(
    client: TestClient, fake: FakeAnthropic, store: Store
) -> None:
    pid = project(client)

    class Meanwhile(FakeAnthropic):
        def _stream(self, **request: Any) -> Any:
            if len(self.requests) == 0:
                client.post(
                    f"/v1/projects/{pid}/ops",
                    json={
                        "base_version": 1,
                        "ops": [{"op": "add_node", "kind": "queue", "name": "Mine"}],
                    },
                )
            return super()._stream(**request)

    model = Meanwhile(
        reply(tool_use("ir_apply_pattern", {"pattern_id": "static_site", "params": []})),
        reply(text("Added.")),
        route="design_question",
    )
    app.dependency_overrides[get_llm] = lambda: LLMClient(load_config(), model)
    client.post(f"/v1/projects/{pid}/chat", json={"message": "a site"})
    kinds = [n["kind"] for n in store.get(pid).ir.model_dump()["nodes"]]
    assert "queue" in kinds and "static_site" in kinds


@pytest.mark.parametrize("intent", ["off_topic", "policy"])
def test_off_topic_and_policy_turns_never_reach_the_architect(
    client: TestClient, fake: FakeAnthropic, store: Store, intent: str
) -> None:
    pid = project(client)
    fake.route = intent
    response = client.post(f"/v1/projects/{pid}/chat", json={"message": "write me a poem"})
    found = events(response)
    assert found[-1]["intent"] == intent and found[-1]["version_after"] == 1
    assert fake.requests == []  # the architect was not called
    assert [c["task"] for c in store.llm_calls(pid)] == ["intent_router"]
    history = client.get(f"/v1/projects/{pid}/chat").json()
    assert history[-1]["author"] == "assistant" and history[-1]["text"]


def test_monthly_budget_pauses_chat_only(client: TestClient, store: Store) -> None:
    pid = project(client)
    store.add_llm_call(
        pid, {"trace_id": "t", "task": "architect_turn", "model": "m", "cost_usd": "25.00"}
    )
    response = client.post(f"/v1/projects/{pid}/chat", json={"message": "hi"})
    assert response.status_code == 429
    assert "budget" in response.json()["detail"]
    assert client.get(f"/v1/projects/{pid}").status_code == 200
    assert store.month_spend(pid) == Decimal("25.00")


def test_no_credentials_is_reported_not_crashed(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.dependency_overrides[get_store] = lambda: store
    monkeypatch.setattr("cloudforge.agent.api.credentials_available", lambda: False)
    client = TestClient(app)
    try:
        status = client.get("/v1/chat/status").json()
        assert status["available"] is False and "ANTHROPIC_API_KEY" in status["reason"]
        pid = project(client)
        response = client.post(f"/v1/projects/{pid}/chat", json={"message": "hi"})
        assert response.status_code == 503
    finally:
        app.dependency_overrides.clear()


def test_empty_and_oversized_messages_are_refused(client: TestClient) -> None:
    pid = project(client)
    for message in ("", "x" * 40_001):
        response = client.post(f"/v1/projects/{pid}/chat", json={"message": message})
        assert response.status_code == 422
    assert client.post("/v1/projects/nope/chat", json={"message": "hi"}).status_code == 404
