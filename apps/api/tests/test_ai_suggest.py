"""Suggestions and options for an AI design, measured on a copy of it (Decision 259)."""

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any, get_args

import pytest
from cloudforge.ai.catalog import AiCatalog, load_ai_catalog
from cloudforge.ai.models import AiIR, Lens
from cloudforge.ai.ops import apply_ai_ops
from cloudforge.ai.options import compare
from cloudforge.ai.patterns import ai_pattern_ops, load_ai_patterns
from cloudforge.ai.projects_api import blank
from cloudforge.ai.suggest import CHANGES, apply, difference, load_ai_advice, measure, suggest
from cloudforge.deps import ROOT
from cloudforge.main import app
from cloudforge.projects_store import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient


def design(catalog: AiCatalog, pattern: str, **need: Any) -> AiIR:
    ir = apply(blank("t"), [{"op": "set_requirements", "patch": need}], catalog) if need else (
        blank("t")
    )  # fmt: skip
    return apply_ai_ops(ir, ai_pattern_ops(ir, catalog, pattern), catalog)


@pytest.fixture
def ai_catalog() -> AiCatalog:
    return load_ai_catalog(ROOT / "packages" / "catalog")


@pytest.fixture
def rag(ai_catalog: AiCatalog) -> AiIR:
    return design(ai_catalog, "rag_chatbot", requests_per_day=1000, use_case="question_answering")


def test_the_advice_file_and_the_code_name_the_same_things(ai_catalog: AiCatalog) -> None:
    assert set(load_ai_advice(ai_catalog).changes) == set(CHANGES)


def test_every_pattern_on_every_lens_gets_suggestions_it_accepts(ai_catalog: AiCatalog) -> None:
    for pattern in load_ai_patterns(ai_catalog.root):
        ir = design(ai_catalog, pattern, requests_per_day=1000)
        for lens in get_args(Lens):
            for s in suggest(ir, ai_catalog, lens).suggestions:
                changed = apply(ir, s.ops, ai_catalog)
                assert changed != ir, (pattern, s.id)
                assert measure(changed, ai_catalog, lens)[0] == s.after


def test_a_smaller_model_shows_its_saving_and_comes_last(ai_catalog: AiCatalog, rag: AiIR) -> None:
    found = suggest(rag, ai_catalog, "direct")
    last = found.suggestions[-1]
    assert last.id == "smaller_model-answer" and "evals" in last.trade_offs[0]
    assert last.after.monthly is not None and found.now.monthly is not None
    assert last.after.monthly < found.now.monthly


def test_a_fallback_costs_nothing_until_it_is_used(ai_catalog: AiCatalog, rag: AiIR) -> None:
    found = suggest(rag, ai_catalog, "direct")
    made = next(s for s in found.suggestions if s.id == "add_fallback-answer")
    assert made.after.monthly == found.now.monthly
    changed = apply(rag, made.ops, ai_catalog)
    assert not any(s.id == made.id for s in suggest(changed, ai_catalog, "direct").suggestions)


def test_the_same_change_is_not_offered_twice(ai_catalog: AiCatalog) -> None:
    """With a high quality target a missing reranker is also a review finding with a fix."""
    ir = design(ai_catalog, "rag_chatbot", requests_per_day=1000, quality_target=0.95)
    for node in [n for n in ir.nodes if n.kind == "reranker"]:
        ir = apply(ir, [{"op": "remove_node", "id": node.id}], ai_catalog)
    ids = [s.id for s in suggest(ir, ai_catalog, "direct").suggestions]
    assert any(i.startswith("fix-QU04") for i in ids)
    assert not any(i.startswith("add_reranker") for i in ids)


def test_two_models_can_share_a_gateway(ai_catalog: AiCatalog) -> None:
    base = apply(
        blank("t"),
        [
            {"op": "add_node", "id": "api", "kind": "api_endpoint", "name": "API"},
            {"op": "add_node", "id": "steps", "kind": "workflow", "name": "Steps"},
            {"op": "add_node", "id": "a", "kind": "chat_model", "name": "A"},
            {"op": "add_node", "id": "b", "kind": "chat_model", "name": "B"},
            {"op": "connect", "from": "user", "to": "api"},
            {"op": "connect", "from": "api", "to": "steps"},
            {"op": "connect", "from": "steps", "to": "a"},
            {"op": "connect", "from": "steps", "to": "b"},
        ],
        ai_catalog,
    )
    made = next(
        s for s in suggest(base, ai_catalog, "direct").suggestions if s.id == "add_gateway-a"
    )
    edges = {(e.from_, e.to) for e in apply(base, made.ops, ai_catalog).edges}
    gateway = "ai_gateway_1"
    assert {("steps", gateway), (gateway, "a"), (gateway, "b")} <= edges
    assert ("steps", "a") not in edges


def test_an_unknown_cost_is_said_to_be_unknown(ai_catalog: AiCatalog) -> None:
    ir = design(ai_catalog, "rag_chatbot")
    found = suggest(ir, ai_catalog, "direct")
    assert found.now.monthly is None and "requests per day" in (found.note or "")
    assert "not known" in difference(found.now, found.suggestions[0].after)["cost"]
    # Bedrock's model prices are not recorded, so nothing there has a price at all.
    aws = design(ai_catalog, "rag_chatbot", requests_per_day=1000)
    assert suggest(aws, ai_catalog, "aws").now.monthly is None


def test_a_part_without_a_price_is_named_beside_the_cost(ai_catalog: AiCatalog, rag: AiIR) -> None:
    ir = rag
    for node in [n for n in ir.nodes if n.kind == "reranker"]:
        ir = apply(ir, [{"op": "remove_node", "id": node.id}], ai_catalog)
    found = suggest(ir, ai_catalog, "direct")
    made = next(s for s in found.suggestions if "reranker" in s.id or "QU04" in s.id)
    assert made.after.monthly == found.now.monthly and made.after.unpriced > found.now.unpriced
    assert difference(found.now, made.after)["not_in_the_cost"] == "1 more with no published price"


def test_ideas_fit_the_design_and_go_when_they_are_done(ai_catalog: AiCatalog, rag: AiIR) -> None:
    ideas = {i.entry: i for i in suggest(rag, ai_catalog, "direct").ideas}
    assert "query_rewriting" in ideas and ideas["query_rewriting"].links
    changed = apply(rag, ideas["query_rewriting"].ops, ai_catalog)
    assert "query_rewriting" not in {i.entry for i in suggest(changed, ai_catalog, "direct").ideas}
    assert suggest(blank("t"), ai_catalog, "direct").ideas == []


def test_options_are_measured_and_keep_the_designs_own_ranking(ai_catalog: AiCatalog) -> None:
    for pattern in load_ai_patterns(ai_catalog.root):
        ir = design(ai_catalog, pattern, requests_per_day=1000, priorities=["quality_first"])
        found = compare(ir, ai_catalog, "direct")
        assert [o.id for o in found.options] == [
            "cost_first", "quality_first", "safety_first", "stays_up",
        ]  # fmt: skip
        for option in found.options:
            made = apply(ir, option.ops, ai_catalog)
            assert made.requirements == ir.requirements
            assert measure(made, ai_catalog, "direct")[0] == option.figures
            assert bool(option.ops) == bool(option.changes)
        by_id = {o.id: o.figures for o in found.options}
        assert (by_id["cost_first"].monthly or 0) <= (found.now.monthly or 0)
        assert by_id["safety_first"].high <= found.now.high


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    store = Store(tmp_path / "s.db")
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_the_routes_answer(client: TestClient, rag: AiIR) -> None:
    body = rag.model_dump(mode="json", by_alias=True)
    found = client.post("/v1/ai/engines/suggestions?lens=gcp", json=body)
    assert found.status_code == 200 and found.json()["suggestions"]
    options = client.post("/v1/ai/engines/options", json=body).json()
    assert Decimal(options["now"]["monthly"]) > 0 and len(options["options"]) == 4


def test_several_models_without_a_fallback_get_one_suggestion(ai_catalog: AiCatalog) -> None:
    ir = design(ai_catalog, "agent_team", requests_per_day=1000)
    found = [
        s for s in suggest(ir, ai_catalog, "direct").suggestions if s.id.startswith("add_fallback")
    ]
    assert len(found) == 1 and "no fallback either" in found[0].trade_offs[-1]


def test_an_unknown_availability_is_said_in_words(ai_catalog: AiCatalog, rag: AiIR) -> None:
    now = suggest(rag, ai_catalog, "direct").now
    known = now.model_copy(update={"availability_pct": Decimal("99.9")})
    unknown = now.model_copy(update={"availability_pct": None})
    assert difference(unknown, unknown)["availability"].startswith("not known")
    assert difference(known, unknown)["availability"] == "99.9% to unknown"
    assert difference(known, known)["availability"] == "stays 99.9%"
