"""AI IR, catalog, validation and operations (AI brief sections 4 and 6; AFR-02)."""

import copy
import json
from typing import Any

import pytest
from cloudforge.ai.catalog import AI_KINDS, AiCatalog, load_ai_catalog
from cloudforge.ai.models import AiIR
from cloudforge.ai.ops import AiOpList, apply_ai_ops
from cloudforge.ai.validate import validate_ai
from cloudforge.catalog.loader import CatalogError
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.ops import OpError
from pydantic import ValidationError

from .conftest import ROOT, read_fixture


@pytest.fixture(scope="module")
def ai_catalog() -> AiCatalog:
    return load_ai_catalog(ROOT / "packages" / "catalog")


@pytest.fixture
def rag() -> dict[str, Any]:
    return copy.deepcopy(read_fixture("ai/rag_chatbot.json"))


def codes(document: dict[str, Any], catalog: AiCatalog) -> list[str]:
    return [i.code for i in validate_ai(AiIR.model_validate(document), catalog)]


def test_example_round_trips(rag: dict[str, Any]) -> None:
    once = json.loads(AiIR.model_validate(rag).model_dump_json())
    assert json.loads(AiIR.model_validate(once).model_dump_json()) == once
    assert once["nodes"][0]["props"] == {"public": True}  # only what was set is stored


def test_unknown_fields_are_refused(rag: dict[str, Any]) -> None:
    rag["nodes"][0]["parent"] = "somewhere"
    with pytest.raises(ValidationError):
        AiIR.model_validate(rag)


def test_the_two_domains_do_not_read_each_other(
    rag: dict[str, Any], three_tier: dict[str, Any]
) -> None:
    with pytest.raises(ValidationError):
        ArchitectureIR.model_validate(rag)
    with pytest.raises(ValidationError):
        AiIR.model_validate(three_tier)


def test_all_26_kinds_load(ai_catalog: AiCatalog) -> None:
    assert set(ai_catalog.kinds) == AI_KINDS
    assert len(AI_KINDS) == 26
    for entry in ai_catalog.kinds.values():
        assert entry.lessons, entry.kind


def test_defaults_and_bounds(ai_catalog: AiCatalog) -> None:
    assert ai_catalog.resolve_props("chat_model", {"tier": "fast"})["max_output_tokens"] == 1024
    with pytest.raises(ValidationError):
        ai_catalog.resolve_props("chat_model", {"tier": "enormous"})
    with pytest.raises(ValidationError):
        ai_catalog.resolve_props("ingestion_pipeline", {"chunk_tokens": 100, "overlap_tokens": 200})


def test_a_bad_kind_file_names_itself(tmp_path: Any) -> None:
    import shutil

    shutil.copytree(ROOT / "packages" / "catalog" / "ai", tmp_path / "ai")
    for name in ("VERSION", "regions.yaml"):
        shutil.copy(ROOT / "packages" / "catalog" / name, tmp_path / name)
    path = tmp_path / "ai" / "kinds" / "tool.yaml"
    path.write_text(path.read_text("utf-8").replace("human_approval", "manager"), "utf-8")
    with pytest.raises(CatalogError, match="tool.yaml"):
        load_ai_catalog(tmp_path)


def test_the_example_is_valid(rag: dict[str, Any], ai_catalog: AiCatalog) -> None:
    assert validate_ai(AiIR.model_validate(rag), ai_catalog) == []


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda d: d["nodes"].append({"id": "x", "kind": "blockchain", "name": "X"}), "unknown_kind"),  # noqa: E501
        (lambda d: d["nodes"].append({"id": "user", "kind": "tool", "name": "X"}), "reserved_id"),
        (lambda d: d["nodes"].append(dict(d["nodes"][0])), "duplicate_id"),
        (lambda d: d["edges"].append({"from": "flow", "to": "nowhere"}), "dangling_edge"),
        (lambda d: d["edges"].append({"from": "flow", "to": "flow"}), "self_edge"),
        (lambda d: d["edges"].append({"from": "user", "to": "answer"}), "user_edge_not_allowed"),
        (lambda d: d["edges"].append({"from": "vectors", "to": "answer"}), "connection_not_allowed"),  # noqa: E501
        (lambda d: d["edges"].append({"from": "flow", "to": "rank", "carries": "fallback"}), "fallback_edge"),  # noqa: E501
        (lambda d: d["placement"].update(primary_region="moon_1"), "unknown_region"),
        (lambda d: d["nodes"][7]["props"].update(tier="huge"), "invalid_prop"),
        (lambda d: d["nodes"][7]["usage"].update(cached_input_share=2), "invalid_usage"),
    ],
)  # fmt: skip
def test_each_fault_is_reported(
    rag: dict[str, Any], ai_catalog: AiCatalog, change: Any, code: str
) -> None:
    change(rag)
    assert code in codes(rag, ai_catalog)


def test_ops_build_a_design(ai_catalog: AiCatalog) -> None:
    blank = AiIR.model_validate(
        {
            "schema_version": "1.0",
            "domain": "ai",
            "project": {"name": "x", "environment": "prod", "owner": "me"},
            "placement": {"primary_region": "au_east"},
        }
    )
    ops = AiOpList.validate_python(
        [
            {"op": "add_node", "kind": "api_endpoint", "name": "API", "id": "api"},
            {"op": "add_node", "kind": "chat_model", "name": "Model"},
            {"op": "connect", "from": "user", "to": "api"},
            {"op": "connect", "from": "api", "to": "chat_model_1"},
            {"op": "update_node", "id": "chat_model_1", "props": {"tier": "fast"},
             "latency": {"first_token_ms": 400, "tokens_per_second": 80, "source": "measured"}},
            {"op": "set_requirements", "patch": {"use_case": "summarisation"}},
            {"op": "record_decision", "topic": "model", "choice": "fast tier", "why": "cheap"},
        ]
    )  # fmt: skip
    built = apply_ai_ops(blank, ops, ai_catalog)
    assert [n.id for n in built.nodes] == ["api", "chat_model_1"]
    assert built.nodes[1].latency and built.nodes[1].latency.first_token_ms == 400
    assert built.requirements.use_case == "summarisation"
    assert built.decisions[0].id == "d1"
    assert blank.nodes == []  # the original is untouched


def test_an_op_that_breaks_the_design_is_refused(
    rag: dict[str, Any], ai_catalog: AiCatalog
) -> None:
    ir = AiIR.model_validate(rag)
    for bad in (
        {"op": "connect", "from": "vectors", "to": "answer"},
        {"op": "update_node", "id": "answer", "props": {"tier": "huge"}},
        {"op": "update_node", "id": "ghost", "name": "Ghost"},
        {"op": "set_requirements", "patch": {"autonomy": "whatever"}},
    ):
        with pytest.raises(OpError):
            apply_ai_ops(ir, AiOpList.validate_python([bad]), ai_catalog)


def test_removing_a_node_removes_its_edges(rag: dict[str, Any], ai_catalog: AiCatalog) -> None:
    ir = AiIR.model_validate(rag)
    after = apply_ai_ops(
        ir, AiOpList.validate_python([{"op": "remove_node", "id": "search"}]), ai_catalog
    )
    assert all("search" not in (e.from_, e.to) for e in after.edges)
