"""Review rules for AI designs and the evaluate and compare routes (AFR-08, AFR-09, AFR-10)."""

import copy
from typing import Any

import pytest
from cloudforge.ai.catalog import AiCatalog, load_ai_catalog
from cloudforge.ai.graph import Design
from cloudforge.ai.lenses import load_lens
from cloudforge.ai.models import LENSES, AiIR
from cloudforge.ai.ops import AiOpList, apply_ai_ops
from cloudforge.ai.review import AiEvaluation, evaluate, load_rules
from cloudforge.ai.rules import RULES
from cloudforge.main import app
from fastapi.testclient import TestClient

from .conftest import ROOT, read_fixture

client = TestClient(app)


@pytest.fixture(scope="module")
def ai_catalog() -> AiCatalog:
    return load_ai_catalog(ROOT / "packages" / "catalog")


@pytest.fixture
def rag() -> dict[str, Any]:
    return copy.deepcopy(read_fixture("ai/rag_chatbot.json"))


def run(document: dict[str, Any], catalog: AiCatalog, lens: str = "direct") -> AiEvaluation:
    return evaluate(Design(AiIR.model_validate(document), catalog), load_lens(catalog, lens))  # type: ignore[arg-type]


def ids(evaluation: AiEvaluation) -> set[str]:
    return {f.rule_id for f in evaluation.review.findings}


def node(document: dict[str, Any], node_id: str) -> dict[str, Any]:
    found: dict[str, Any] = next(n for n in document["nodes"] if n["id"] == node_id)
    return found


def without(document: dict[str, Any], node_id: str) -> None:
    document["nodes"] = [n for n in document["nodes"] if n["id"] != node_id]
    document["edges"] = [e for e in document["edges"] if node_id not in (e["from"], e["to"])]


def test_every_rule_has_a_condition_and_lessons_that_exist(ai_catalog: AiCatalog) -> None:
    import yaml

    specs = load_rules(ai_catalog.root / "rules" / "review.yaml")
    curriculum = yaml.safe_load((ai_catalog.root / "curriculum.yaml").read_text("utf-8"))
    lessons = set(curriculum["lessons"])
    assert set(specs) == set(RULES)
    assert len(specs) >= 40
    for spec in specs.values():
        assert spec.lessons and set(spec.lessons) <= lessons, spec.id


def test_the_golden_design_is_over_budget_and_says_what_is_unknown(
    rag: dict[str, Any], ai_catalog: AiCatalog
) -> None:
    found = ids(run(rag, ai_catalog))
    assert {"CT01", "CT03", "RL08"} <= found
    assert not found & {"QU01", "SA02", "SA06", "OP01"}


def test_findings_are_ordered_by_severity(rag: dict[str, Any], ai_catalog: AiCatalog) -> None:
    review = run(rag, ai_catalog).review
    order = [f.severity for f in review.findings]
    assert order == sorted(order, key=["high", "medium", "low"].index)
    assert review.high + review.medium + review.low == len(review.findings)


def test_no_eval_suite_and_no_tracing_are_found(rag: dict[str, Any], ai_catalog: AiCatalog) -> None:
    without(rag, "evals")
    without(rag, "traces")
    assert {"QU01", "OP01"} <= ids(run(rag, ai_catalog))


def test_a_retriever_with_no_index_is_found(rag: dict[str, Any], ai_catalog: AiCatalog) -> None:
    without(rag, "vectors")
    assert "QU07" in ids(run(rag, ai_catalog))


def test_an_action_tool_needs_approval_and_an_injection_check(
    rag: dict[str, Any], ai_catalog: AiCatalog
) -> None:
    rag["requirements"]["autonomy"] = "act_with_approval"
    rag["requirements"]["untrusted_input"] = True
    node(rag, "screen")["props"]["injection_check"] = False
    rag["nodes"].append(
        {"id": "refund", "kind": "tool", "name": "Refund", "props": {"effect": "action"}}
    )
    rag["edges"].append({"from": "flow", "to": "refund", "carries": "tool_call"})
    result = run(rag, ai_catalog)
    assert {"SA01", "SA02"} <= ids(result)
    rag["requirements"]["autonomy"] = "answer_only"
    assert "SA03" in ids(run(rag, ai_catalog))


def test_personal_data_without_redaction_is_found(
    rag: dict[str, Any], ai_catalog: AiCatalog
) -> None:
    rag["requirements"]["personal_data"] = True
    node(rag, "screen")["props"]["pii_redaction"] = False
    assert "PR01" in ids(run(rag, ai_catalog))


def test_residency_is_raised_only_for_the_providers_own_api(
    rag: dict[str, Any], ai_catalog: AiCatalog
) -> None:
    rag["requirements"]["data_residency"] = "AU"
    assert "PR02" in ids(run(rag, ai_catalog, "direct"))
    assert "PR02" not in ids(run(rag, ai_catalog, "aws"))


def test_a_prompt_that_does_not_fit_is_high(rag: dict[str, Any], ai_catalog: AiCatalog) -> None:
    node(rag, "answer")["usage"]["input_tokens_per_call"] = 1_900_000
    hits = [f for f in run(rag, ai_catalog).review.findings if f.rule_id == "RL03"]
    assert hits and hits[0].severity == "high" and hits[0].node_id == "answer"


@pytest.mark.parametrize("lens", LENSES)
def test_every_offered_fix_applies_and_clears_its_finding(
    rag: dict[str, Any], ai_catalog: AiCatalog, lens: str
) -> None:
    # A deliberately poor design, so many rules fire.
    without(rag, "evals")
    without(rag, "traces")
    without(rag, "screen")
    rag["edges"].append({"from": "chat", "to": "flow", "carries": "request"})
    rag["requirements"]["quality_target"] = 0.95
    without(rag, "rank")
    node(rag, "chat")["props"].update(public=True, auth_required=False)
    node(rag, "answer")["props"].update(max_retries=0, prompt_caching=False)
    node(rag, "search")["props"].update(citations=False)
    ir = AiIR.model_validate(rag)
    before = run(rag, ai_catalog, lens).review.findings
    fixable = [f for f in before if f.fix]
    assert len({f.rule_id for f in fixable}) >= 6
    for finding in fixable:
        ops = AiOpList.validate_python(finding.fix)
        fixed = apply_ai_ops(ir, ops, ai_catalog)
        after = evaluate(Design(fixed, ai_catalog), load_lens(ai_catalog, lens)).review  # type: ignore[arg-type]
        same = [
            f
            for f in after.findings
            if (f.rule_id, f.node_id) == (finding.rule_id, finding.node_id)
        ]
        assert not same, finding.rule_id


def test_evaluate_and_compare_routes(rag: dict[str, Any]) -> None:
    one = client.post("/v1/ai/engines/evaluate?lens=aws", json=rag)
    assert one.status_code == 200, one.text
    assert one.json()["lens"] == "aws"
    both = client.post("/v1/ai/engines/compare", json=rag)
    assert both.status_code == 200, both.text
    lenses = both.json()["lenses"]
    assert set(lenses) == set(LENSES)
    assert lenses["direct"]["cost"]["monthly_usd"] != lenses["aws"]["cost"]["monthly_usd"]


def test_an_invalid_design_is_refused(rag: dict[str, Any]) -> None:
    rag["edges"].append({"from": "chat", "to": "ghost", "carries": "request"})
    assert client.post("/v1/ai/engines/evaluate", json=rag).status_code == 422
