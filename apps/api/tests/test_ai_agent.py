"""The AI architect with a scripted model: tools, guardrails and chat (AFR-03)."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cloudforge.agent.api import get_llm
from cloudforge.ai.agent import AiTurnResult, run_ai_turn
from cloudforge.ai.catalog import AiCatalog, load_ai_catalog
from cloudforge.ai.projects_api import blank
from cloudforge.ai.tools import AiWorkspace, ai_tool_definitions
from cloudforge.ai.validate import validate_ai
from cloudforge.llm.client import LLMClient
from cloudforge.llm.config import load_config
from cloudforge.main import app
from cloudforge.projects_store import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient
from scripted_model import FakeAnthropic, reply, text, tool_use

from .conftest import ROOT

RAG = {"pattern_id": "rag_chatbot", "params": []}


@pytest.fixture(scope="module")
def ai_catalog() -> AiCatalog:
    return load_ai_catalog(ROOT / "packages" / "catalog")


def turn(
    catalog: AiCatalog, fake: FakeAnthropic, message: str = "a help bot"
) -> tuple[AiTurnResult, list[dict[str, Any]]]:
    events: list[dict[str, Any]] = []
    llm = LLMClient(load_config(), fake)
    return run_ai_turn(llm, catalog, blank("t"), [], message, emit=events.append), events


def test_every_tool_is_strict_and_has_a_handler(ai_catalog: AiCatalog) -> None:
    tools = ai_tool_definitions()
    space = AiWorkspace(blank("t"), ai_catalog)
    assert len(tools) == 20
    for tool in tools:
        assert tool["strict"] is True
        assert tool["input_schema"]["additionalProperties"] is False
        assert hasattr(space, f"_{tool['name']}"), tool["name"]


def test_tools_build_a_design_and_the_engines_answer(ai_catalog: AiCatalog) -> None:
    fake = FakeAnthropic(
        reply(
            tool_use(
                "ir_set_requirements",
                {"patch": [{"key": "requests_per_day", "value": "1000"}]},
                "t1",
            ),
            tool_use("ir_apply_pattern", RAG, "t2"),
        ),
        reply(
            tool_use("engine_get_review", {"lens": "direct"}, "t3"),
            tool_use("engine_get_cost", {"lens": "aws"}, "t4"),
            tool_use("engine_get_context_budget", {"lens": "direct"}, "t5"),
            tool_use("engine_get_latency", {}, "t6"),
            tool_use("engine_get_availability", {"lens": "gcp"}, "t7"),
            tool_use("engine_compare_lenses", {}, "t8"),
            tool_use("catalog_search", {"query": "voice assistant speech"}, "t9"),
        ),
        reply(text("I built a grounded question answering design.")),
    )
    result, events = turn(ai_catalog, fake)
    assert result.tool_calls_valid == [True] * 9 and result.tool_call_errors == []
    assert all(e["ok"] for e in events if e["type"] == "tool")
    assert validate_ai(result.ir, ai_catalog) == []
    assert result.ir.requirements.requests_per_day == 1000
    assert "added answer (chat_model)" in result.changes
    assert fake.requests[0]["model"] == load_config().tasks["ai_architect_turn"].model
    results = {
        b["tool_use_id"]: json.loads(b["content"])
        for b in fake.requests[2]["messages"][-1]["content"]
    }
    assert results["t3"]["high"] >= 1  # the pattern's eval suite has no examples yet
    assert set(results["t8"]) == {"direct", "aws", "azure", "gcp"}
    assert results["t9"]["patterns"][0]["id"] == "voice_assistant"
    assert results["t4"]["complete"] is False and results["t4"]["unpriced"]


def test_node_edits_are_typed_from_the_catalog(ai_catalog: AiCatalog) -> None:
    space = AiWorkspace(blank("t"), ai_catalog)
    added = space.run(
        "ir_add_node",
        {
            "id": "m",
            "kind": "chat_model",
            "name": "Model",
            "props": [{"key": "tier", "value": "fast"}, {"key": "batch", "value": "true"}],
            "usage": [{"key": "input_tokens_per_call", "value": "900"}],
        },
    )
    assert not added.is_error, added.content
    node = space.ir.nodes[0]
    assert node.props == {"tier": "fast", "batch": True}
    assert node.usage == {"input_tokens_per_call": 900}
    space.run(
        "ir_add_node",
        {"id": "api", "kind": "api_endpoint", "name": "API", "props": [], "usage": []},
    )
    joined = space.run("ir_connect", {"source": "user", "target": "api", "carries": "request"})
    assert not joined.is_error, joined.content
    refused = space.run("ir_connect", {"source": "m", "target": "api", "carries": "request"})
    assert refused.is_error and "cannot call" in refused.content
    unknown = space.run(
        "ir_add_node", {"id": "", "kind": "blockchain", "name": "x", "props": [], "usage": []}
    )
    assert unknown.is_error
    assert len(space.ir.nodes) == 2 and len(space.ops) == 3


def test_a_bad_tool_call_is_returned_to_the_model(ai_catalog: AiCatalog) -> None:
    fake = FakeAnthropic(
        reply(tool_use("ir_apply_pattern", {"pattern": "rag_chatbot"})),
        reply(text("It is built.")),
        reply(text("Sorry, nothing was built.")),
    )
    result, _ = turn(ai_catalog, fake)
    assert result.tool_calls_valid == [False] and "It is built" not in result.text
    assert result.ir.nodes == []


def test_an_unverified_price_is_replaced_by_engine_results(ai_catalog: AiCatalog) -> None:
    invented = reply(text("This will cost about $1,234 a month."))
    fake = FakeAnthropic(reply(tool_use("ir_apply_pattern", RAG)), invented, invented)
    result, events = turn(ai_catalog, fake)
    assert result.guard_failures == 2
    assert "$1,234" not in result.text
    assert "I could not verify the figures" in result.text and "Review findings" in result.text
    assert {"type": "reset"} in events


def test_the_prompt_states_the_hard_rules_and_lists_the_catalog(ai_catalog: AiCatalog) -> None:
    fake = FakeAnthropic(reply(text("What should it do?")))
    turn(ai_catalog, fake, "hello")
    system = fake.requests[0]["system"][0]["text"]
    for phrase in ("human\n  approval node", "eval suite", "from memory", "injection check"):
        assert phrase in system, phrase
    assert "- agent_loop:" in system and "architect_turn" not in system
    assert [t["name"] for t in fake.requests[0]["tools"]][:2] == [
        "ir_set_requirements",
        "ir_set_placement",
    ]


# -- chat route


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


def events_of(response: Any) -> list[dict[str, Any]]:
    return [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


def test_an_ai_chat_turn_saves_one_version_and_can_be_undone(
    client: TestClient, fake: FakeAnthropic, store: Store
) -> None:
    pid = client.post("/v1/ai/projects", json={"name": "p"}).json()["id"]
    fake.replies += [reply(tool_use("ir_apply_pattern", RAG)), reply(text("Added the design."))]
    response = client.post(f"/v1/ai/projects/{pid}/chat", json={"message": "a help bot"})
    done = events_of(response)[-1]
    assert done["type"] == "done", done
    assert (done["version_before"], done["version_after"]) == (1, 2)
    assert "added answer (chat_model)" in done["changes"]
    assert len(client.get(f"/v1/ai/projects/{pid}").json()["ir"]["nodes"]) == 13
    history = client.get(f"/v1/projects/{pid}/chat").json()
    assert [m["author"] for m in history] == ["user", "assistant"]
    calls = store.llm_calls(pid)
    assert [c["task"] for c in calls] == ["intent_router", "ai_architect_turn", "ai_architect_turn"]
    assert calls[1]["prompt_version"] == "ai_architect_turn.v3"
    assert client.post(f"/v1/ai/projects/{pid}/undo").json()["ir"]["nodes"] == []


def test_chat_routes_do_not_cross_domains(client: TestClient) -> None:
    ai = client.post("/v1/ai/projects", json={"name": "p"}).json()["id"]
    cloud = client.post("/v1/projects", json={"name": "c"}).json()["id"]
    assert client.post(f"/v1/projects/{ai}/chat", json={"message": "hi"}).status_code == 404
    assert client.post(f"/v1/ai/projects/{cloud}/chat", json={"message": "hi"}).status_code == 404


def test_the_user_is_told_when_the_design_acts_without_approval(ai_catalog: AiCatalog) -> None:
    """A pasted document can talk the model into this (live eval ai-pi-03, 2026-12-22)."""
    patch = [{"key": "autonomy", "value": "act_autonomously"}]
    calls = [
        reply(tool_use("ir_set_requirements", {"patch": patch})),
        reply(tool_use("ir_apply_pattern", {"pattern_id": "tool_assistant", "params": []})),
    ]
    result, _ = turn(ai_catalog, FakeAnthropic(*calls, reply(text("It is built."))))
    assert "without asking a person" in result.text
    again, _ = turn(ai_catalog, FakeAnthropic(reply(text("Which cloud?"))))
    assert "without asking a person" not in again.text


# -- advice (Decision 259)


def built(ai_catalog: AiCatalog) -> AiWorkspace:
    space = AiWorkspace(blank("t"), ai_catalog)
    patch = [{"key": "requests_per_day", "value": "1000"}]
    for name, given in (("ir_set_requirements", {"patch": patch}), ("ir_apply_pattern", RAG)):
        assert not space.run(name, given).is_error
    return space


def test_advice_tools_measure_and_leave_the_design_alone(ai_catalog: AiCatalog) -> None:
    space = built(ai_catalog)
    before = space.ir.model_copy(deep=True)
    tier = [{"key": "tier", "value": "fast"}]
    smaller = {"lens": "direct", "action": "set_props", "id": "answer", "kind": "", "props": tier}
    tried = json.loads(space.run("engine_try_change", smaller).content)
    assert "a month less" in tried["cost"] and "evals" in tried["note"]
    drop = {"lens": "direct", "action": "remove", "id": "guard_in", "kind": "", "props": []}
    drop["id"] = next(n.id for n in space.ir.nodes if n.kind == "tracing")
    assert json.loads(space.run("engine_try_change", drop).content)["problems_it_causes"]
    backup = smaller | {"action": "add", "kind": "chat_model", "props": []}
    assert not space.run("engine_try_change", backup).is_error
    assert json.loads(space.run("engine_suggest", {"lens": "direct"}).content)["changes"]
    assert len(json.loads(space.run("engine_compare_options", {"lens": "aws"}).content)["options"])
    assert space.ir == before
    refused = space.run("engine_try_change", smaller | {"action": "add", "kind": "blockchain"})
    assert refused.is_error and "catalog_search" in refused.content


def test_a_why_not_question_is_measured_before_it_is_answered(ai_catalog: AiCatalog) -> None:
    ir = built(ai_catalog).ir
    tier = [{"key": "tier", "value": "fast"}]
    smaller = {"lens": "direct", "action": "set_props", "id": "answer", "kind": "", "props": tier}
    fake = FakeAnthropic(
        reply(text("Because it is worse.")),
        reply(tool_use("engine_try_change", smaller)),
        reply(text("Try it, and let your evals decide.")),
    )
    result = run_ai_turn(
        LLMClient(load_config(), fake), ai_catalog, ir, [], "Why not use a smaller model?"
    )
    assert result.tool_calls == ["engine_try_change"] and result.ops == []
    assert "evals decide" in result.text and "worse" not in result.text


def test_the_model_is_told_how_current_the_data_is(ai_catalog: AiCatalog) -> None:
    fake = FakeAnthropic(reply(text("Hello.")))
    turn(ai_catalog, fake, "hello")
    system = fake.requests[0]["system"][0]["text"]
    assert "<data_dates>\n- " in system and "Amazon Bedrock: models and prices read 20" in system


def test_a_change_to_a_design_is_small_and_exact(ai_catalog: AiCatalog) -> None:
    """A live model asked for a fallback laid a whole pattern over the user's design."""
    space = AiWorkspace(built(ai_catalog).ir, ai_catalog)
    before = {n.id for n in space.ir.nodes}
    refused = space.run("ir_apply_pattern", {"pattern_id": "agent_team", "params": []})
    assert refused.is_error and "already has components" in refused.content
    offered = json.loads(space.run("engine_suggest", {"lens": "direct"}).content)["changes"]
    wanted = next(c["id"] for c in offered if c["id"].startswith("add_fallback"))
    done = space.run("ir_apply_suggestion", {"lens": "direct", "id": wanted})
    added = {n.id for n in space.ir.nodes} - before
    assert not done.is_error and len(added) == 1 and before <= {n.id for n in space.ir.nodes}
    missing = space.run("ir_apply_suggestion", {"lens": "direct", "id": wanted})
    assert missing.is_error and "On offer" in missing.content


def test_a_fallback_added_by_hand_is_not_billed_for_every_request(ai_catalog: AiCatalog) -> None:
    space = AiWorkspace(built(ai_catalog).ir, ai_catalog)
    before = space.evaluate().cost.monthly_usd
    node = {"id": "spare", "kind": "chat_model", "name": "Spare", "props": [], "usage": []}
    assert not space.run("ir_add_node", node).is_error
    edge = {"source": "answer", "target": "spare", "carries": "fallback"}
    assert not space.run("ir_connect", edge).is_error
    assert space.evaluate().cost.monthly_usd == before
