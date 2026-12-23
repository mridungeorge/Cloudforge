"""Context, latency and availability for AI designs (AFR-06, AFR-07, ANFR-01, ANFR-03)."""

import copy
from decimal import ROUND_DOWN, Decimal
from typing import Any

import pytest
from cloudforge.ai.availability import assess
from cloudforge.ai.catalog import AiCatalog, load_ai_catalog
from cloudforge.ai.context import budgets
from cloudforge.ai.graph import Design
from cloudforge.ai.latency import budget
from cloudforge.ai.lenses import load_lens
from cloudforge.ai.models import AiIR

from .conftest import ROOT, read_fixture


@pytest.fixture(scope="module")
def ai_catalog() -> AiCatalog:
    return load_ai_catalog(ROOT / "packages" / "catalog")


@pytest.fixture
def rag() -> dict[str, Any]:
    return copy.deepcopy(read_fixture("ai/rag_chatbot.json"))


def design(document: dict[str, Any], catalog: AiCatalog) -> Design:
    return Design(AiIR.model_validate(document), catalog)


def node(document: dict[str, Any], node_id: str) -> dict[str, Any]:
    found: dict[str, Any] = next(n for n in document["nodes"] if n["id"] == node_id)
    return found


# -- context


def test_context_parts_and_headroom(rag: dict[str, Any], ai_catalog: AiCatalog) -> None:
    (found,) = budgets(design(rag, ai_catalog), load_lens(ai_catalog, "direct"))
    assert {p.label: p.tokens for p in found.parts} == {
        "System prompt": 800,
        "Retrieved by Retriever": 4000,
        "The request and conversation": 1200,
    }
    assert found.status == "ok" and found.largest == "Retrieved by Retriever"
    assert found.window == 1_000_000 and found.headroom == 1_000_000 - 6000 - 800
    assert found.source_url


def test_context_faults(rag: dict[str, Any], ai_catalog: AiCatalog) -> None:
    lens = load_lens(ai_catalog, "direct")
    answer = node(rag, "answer")
    answer["usage"]["input_tokens_per_call"] = 999_500
    assert budgets(design(rag, ai_catalog), lens)[0].status == "over_window"
    answer["usage"]["input_tokens_per_call"] = 3000  # less than prompt plus retrieval
    assert budgets(design(rag, ai_catalog), lens)[0].status == "parts_exceed_input"
    answer["usage"]["input_tokens_per_call"] = 6000
    answer["props"]["max_output_tokens"] = 128_000
    assert budgets(design(rag, ai_catalog), lens)[0].status == "ok"
    answer["overrides"] = {"direct": {"model": "not-a-model"}}
    assert budgets(design(rag, ai_catalog), lens)[0].status == "unknown"


# -- latency


def test_latency_is_unknown_until_every_hop_has_a_figure(
    rag: dict[str, Any], ai_catalog: AiCatalog
) -> None:
    (path,) = budget(design(rag, ai_catalog)).paths
    assert path.total_ms is None and path.meets_total is None
    assert "Answer model" in path.unknown and "Help centre" not in path.unknown
    assert "Evals" not in [h.name for h in path.hops]  # nothing waits for the eval suite


def test_latency_adds_stated_figures(rag: dict[str, Any], ai_catalog: AiCatalog) -> None:
    """Six 100 ms hops, plus the model: 600 first token + 400 tokens at 80 a second = 5,600."""
    for hop in ("screen", "flow", "search", "embed", "vectors", "rank", "check"):
        node(rag, hop)["latency"] = {"total_ms": 100, "source": "assumed"}
    node(rag, "answer")["latency"] = {
        "first_token_ms": 600,
        "tokens_per_second": 80,
        "source": "measured",
    }
    (path,) = budget(design(rag, ai_catalog)).paths
    assert path.unknown == []
    assert path.total_ms == 700 + 600 + 5000
    assert path.first_token_ms == 1300  # everything but the writing
    assert path.meets_total is True and path.meets_first_token is True
    rag["requirements"]["latency_first_token_ms_p95"] = 1000
    assert budget(design(rag, ai_catalog)).paths[0].meets_first_token is False


# -- availability


def test_availability_is_unknown_without_a_published_figure(
    rag: dict[str, Any], ai_catalog: AiCatalog
) -> None:
    found = assess(design(rag, ai_catalog), load_lens(ai_catalog, "direct"))
    assert found.composite_pct is None
    (path,) = found.paths
    assert path.unknown == ["Answer model"] and path.meets_target is None
    assert "Answer flow" in path.not_counted  # your own code is not given a figure


def test_availability_multiplies_published_figures(
    rag: dict[str, Any], ai_catalog: AiCatalog
) -> None:
    """On AWS: guardrails, embeddings, reranker and the model are Bedrock at 99.9 each, and the
    S3 Vectors index has no published figure, so the path is unknown until it is replaced."""
    aws = load_lens(ai_catalog, "aws")
    found = assess(design(rag, ai_catalog), aws)
    assert found.paths[0].unknown == ["Passages"]
    rag["nodes"] = [n for n in rag["nodes"] if n["id"] != "vectors"]
    rag["edges"] = [e for e in rag["edges"] if "vectors" not in (e["from"], e["to"])]
    (path,) = assess(design(rag, ai_catalog), aws).paths
    assert len(path.components) == 5
    expected = (Decimal("0.999") ** 5 * 100).quantize(Decimal("0.0001"), ROUND_DOWN)
    assert path.composite_pct == expected
    assert path.meets_target is False  # 99.5009 against a 99.9 target
    assert all(c.source_url for c in path.components)


def test_an_independent_fallback_counts_as_a_second_copy(
    rag: dict[str, Any], ai_catalog: AiCatalog
) -> None:
    rag["nodes"] = [n for n in rag["nodes"] if n["id"] in ("chat", "answer")]
    rag["edges"] = [{"from": "user", "to": "chat"}, {"from": "chat", "to": "answer"}]
    rag["nodes"].append({"id": "backup", "kind": "chat_model", "name": "Backup"})
    rag["edges"].append({"from": "answer", "to": "backup", "carries": "fallback"})
    aws = load_lens(ai_catalog, "aws")
    assert assess(design(rag, ai_catalog), aws).composite_pct == Decimal("99.9000")
    rag["nodes"][-1]["props"] = {"independent_endpoint": True}
    assert assess(design(rag, ai_catalog), aws).composite_pct == Decimal("99.9999")


def test_engine_recompute_p95_is_under_500_ms_for_100_nodes(ai_catalog: AiCatalog) -> None:
    """ANFR-03: cost, budgets, availability and review together for a 100-node design."""
    import time

    from cloudforge.ai.graph import Design
    from cloudforge.ai.lenses import load_lens
    from cloudforge.ai.models import AiIR
    from cloudforge.ai.projects_api import blank
    from cloudforge.ai.review import evaluate
    from cloudforge.ai.validate import validate_ai

    data = blank("big").model_dump(mode="json", by_alias=True)
    data["nodes"] = [
        {"id": "entry", "kind": "api_endpoint", "name": "API"},
        {"id": "agent", "kind": "agent_loop", "name": "Agent"},
        {"id": "model", "kind": "chat_model", "name": "Model"},
        {"id": "evals", "kind": "eval_suite", "name": "Evals"},
    ] + [{"id": f"tool_{i}", "kind": "tool", "name": f"Tool {i}"} for i in range(96)]
    data["edges"] = [
        {"from": "entry", "to": "agent"},
        {"from": "agent", "to": "model"},
        {"from": "evals", "to": "agent", "carries": "evaluates"},
    ] + [{"from": "agent", "to": f"tool_{i}", "carries": "tool_call"} for i in range(96)]
    ir = AiIR.model_validate(data)
    assert len(ir.nodes) == 100 and not validate_ai(ir, ai_catalog)
    for lens_name in ("direct", "aws"):
        lens = load_lens(ai_catalog, lens_name)
        took = []
        for _ in range(20):
            started = time.perf_counter()
            evaluate(Design(ir, ai_catalog), lens)
            took.append(time.perf_counter() - started)
        assert sorted(took)[18] < 0.5, (lens_name, sorted(took)[18])
