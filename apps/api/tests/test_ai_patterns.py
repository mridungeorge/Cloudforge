"""Reference patterns and the three golden AI designs (AFR-09)."""

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from cloudforge.ai.catalog import AiCatalog, load_ai_catalog
from cloudforge.ai.graph import Design
from cloudforge.ai.lenses import load_lens
from cloudforge.ai.models import AiIR
from cloudforge.ai.ops import apply_ai_ops
from cloudforge.ai.patterns import ai_pattern_ops, load_ai_patterns
from cloudforge.ai.projects_api import blank
from cloudforge.ai.review import AiEvaluation, evaluate
from cloudforge.ai.validate import validate_ai
from cloudforge.main import app
from cloudforge.projects_store import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient

from .conftest import ROOT, read_fixture

client = TestClient(app)
PATTERNS = [
    "rag_chatbot",
    "document_extraction",
    "tool_assistant",
    "coding_agent",
    "voice_assistant",
    "batch_classifier",
    "tuned_small_model",
    "agent_team",
]


@pytest.fixture(scope="module")
def ai_catalog() -> AiCatalog:
    return load_ai_catalog(ROOT / "packages" / "catalog")


@pytest.fixture(autouse=True)
def store(tmp_path: Path) -> Iterator[Store]:
    made = Store(tmp_path / "test.db")
    app.dependency_overrides[get_store] = lambda: made
    yield made
    del app.dependency_overrides[get_store]


def golden(name: str, catalog: AiCatalog, lens: str = "direct") -> AiEvaluation:
    ir = AiIR.model_validate(read_fixture(f"ai/{name}.json"))
    assert validate_ai(ir, catalog) == []
    return evaluate(Design(ir, catalog), load_lens(catalog, lens))  # type: ignore[arg-type]


def test_there_are_eight_patterns_each_tied_to_a_lesson(ai_catalog: AiCatalog) -> None:
    patterns = load_ai_patterns(ai_catalog.root)
    curriculum = yaml.safe_load((ai_catalog.root / "curriculum.yaml").read_text("utf-8"))
    assert sorted(patterns) == sorted(PATTERNS)
    assert all(p.lesson in curriculum["lessons"] for p in patterns.values())


@pytest.mark.parametrize("pattern_id", PATTERNS)
def test_a_pattern_applies_to_a_blank_design_without_structural_findings(
    pattern_id: str, ai_catalog: AiCatalog
) -> None:
    ir = apply_ai_ops(blank("x"), ai_pattern_ops(blank("x"), ai_catalog, pattern_id), ai_catalog)
    assert validate_ai(ir, ai_catalog) == []
    found = {
        f.rule_id
        for f in evaluate(Design(ir, ai_catalog), load_lens(ai_catalog, "direct")).review.findings
    }
    # Nothing a pattern could have got right by itself is left wrong.
    assert not found & {
        "QU01",
        "QU03",
        "QU07",
        "SA04",
        "SA05",
        "SA07",
        "OP01",
        "OP05",
        "OP06",
        "RL04",
    }
    assert ir.decisions and ir.decisions[0].choice == "open"


def test_a_second_pattern_reuses_tracing_and_evals(ai_catalog: AiCatalog) -> None:
    ir = apply_ai_ops(blank("x"), ai_pattern_ops(blank("x"), ai_catalog, "rag_chatbot"), ai_catalog)
    ir = apply_ai_ops(ir, ai_pattern_ops(ir, ai_catalog, "tool_assistant"), ai_catalog)
    kinds = [n.kind for n in ir.nodes]
    assert kinds.count("tracing") == 1 and kinds.count("eval_suite") == 1
    assert kinds.count("api_endpoint") == 2
    assert validate_ai(ir, ai_catalog) == []


def test_pattern_params_override_props_and_bad_ones_are_refused(ai_catalog: AiCatalog) -> None:
    ops = ai_pattern_ops(blank("x"), ai_catalog, "tool_assistant", {"agent.max_steps": 5})
    ir = apply_ai_ops(blank("x"), ops, ai_catalog)
    assert next(n for n in ir.nodes if n.id == "agent").props["max_steps"] == 5
    from cloudforge.agent.patterns import PatternError

    with pytest.raises(PatternError):
        ai_pattern_ops(blank("x"), ai_catalog, "tool_assistant", {"ghost.max_steps": 5})
    with pytest.raises(PatternError):
        ai_pattern_ops(blank("x"), ai_catalog, "nope")


def test_pattern_routes_list_and_apply_in_one_undoable_step() -> None:
    assert len(client.get("/v1/ai/patterns").json()) == 8
    project = client.post("/v1/ai/projects", json={"name": "p"}).json()
    body = {"base_version": project["version"], "pattern_id": "voice_assistant"}
    applied = client.post(f"/v1/ai/projects/{project['id']}/patterns", json=body)
    assert applied.status_code == 200, applied.text
    assert applied.json()["version"] == project["version"] + 1
    assert len(applied.json()["ir"]["nodes"]) == 9
    assert client.post(f"/v1/ai/projects/{project['id']}/patterns", json=body).status_code == 409
    unknown = {"base_version": applied.json()["version"], "pattern_id": "nope"}
    assert client.post(f"/v1/ai/projects/{project['id']}/patterns", json=unknown).status_code == 422
    undone = client.post(f"/v1/ai/projects/{project['id']}/undo").json()
    assert undone["ir"]["nodes"] == []


def test_golden_tool_assistant_cost_and_findings(ai_catalog: AiCatalog) -> None:
    # 3,000 requests a day x 730/24 days = 91,250 a month; 4 model calls each = 365,000 calls.
    # Input 4,000 tokens a call = 1,460 MTok, half cached: 730 MTok at USD 2.00 = 1,460.00 and
    # 730 MTok cached at USD 0.10 = 73.00. Output 300 tokens = 109.5 MTok at USD 10.00 = 1,095.00.
    result = golden("tool_assistant", ai_catalog)
    assert result.cost.monthly_usd == Decimal("2628.00")
    assert not result.cost.complete
    found = {f.rule_id for f in result.review.findings}
    assert {"CT03", "RL08"} <= found
    assert not found & {"SA01", "SA02", "SA04", "SA05", "CT01"}


def test_golden_batch_classifier_cost_and_findings(ai_catalog: AiCatalog) -> None:
    # 200,000 a day x 730/24 = 6,083,333.33 a month. Input 1,200 tokens = 7,300 MTok at the
    # batch price USD 0.05 = 365.00. Output 60 tokens = 365 MTok at batch USD 0.25 = 91.25.
    result = golden("batch_classifier", ai_catalog)
    assert result.cost.monthly_usd == Decimal("456.25")
    assert result.cost.complete
    found = {f.rule_id for f in result.review.findings}
    # Outsiders' text reaches a model whose flow can act, and nothing checks it first.
    assert "SA01" in found
    assert not found & {"CT01", "CT05", "SA02"}


def test_the_agent_team_pattern_credits_its_reference_and_keeps_actions_approved(
    ai_catalog: AiCatalog,
) -> None:
    pattern = load_ai_patterns(ai_catalog.root)["agent_team"]
    assert pattern.reference is not None
    assert pattern.reference.url == "https://github.com/openbot-hub/openbot"
    ir = apply_ai_ops(blank("x"), ai_pattern_ops(blank("x"), ai_catalog, "agent_team"), ai_catalog)
    design = Design(ir, ai_catalog)
    found = {f.rule_id for f in evaluate(design, load_lens(ai_catalog, "direct")).review.findings}
    # Three agents, each limited; the one action waits for a person; code runs without network.
    assert len(design.of("agent_loop")) == 3
    assert not found & {"SA01", "SA02", "SA08", "RL09"}
