"""The architect's tools (brief section 5). Covers FR-02 and FR-04."""

import json
from typing import Any

import pytest
from cloudforge.agent.diff import changes
from cloudforge.agent.patterns import load_patterns, pattern_ops
from cloudforge.agent.tools import Workspace, tool_definitions
from cloudforge.catalog.loader import Catalog
from cloudforge.generate.aws import generate
from cloudforge.ir.models import ArchitectureIR, Placement, Project
from cloudforge.ir.ops import apply_ops
from cloudforge.ir.validate import validate_graph
from jsonschema import Draft202012Validator

PATTERNS = [
    "container_platform",
    "data_lake",
    "event_pipeline",
    "hub_and_spoke",
    "serverless_api",
    "static_site",
    "three_tier_web",
]


def blank() -> ArchitectureIR:
    return ArchitectureIR(
        schema_version="1.0",
        project=Project(name="t", environment="prod", owner="me"),
        placement=Placement(primary_region="au_east"),
    )


def run(space: Workspace, name: str, tool_input: dict[str, Any]) -> tuple[Any, bool]:
    result = space.run(name, tool_input)
    return json.loads(result.content), result.is_error


def test_the_seven_patterns_exist(catalog: Catalog) -> None:
    assert sorted(load_patterns(catalog.root)) == PATTERNS


@pytest.mark.parametrize("pattern_id", PATTERNS)
def test_pattern_builds_a_valid_design_that_generates(pattern_id: str, catalog: Catalog) -> None:
    ir = apply_ops(blank(), pattern_ops(blank(), catalog, pattern_id, {}), catalog)
    assert validate_graph(ir, catalog) == []
    assert generate(ir, catalog)


def test_patterns_share_the_network(catalog: Catalog) -> None:
    ir = apply_ops(blank(), pattern_ops(blank(), catalog, "hub_and_spoke", {}), catalog)
    ir = apply_ops(ir, pattern_ops(ir, catalog, "container_platform", {}), catalog)
    assert sum(n.kind == "network" for n in ir.nodes) == 1
    assert sum(n.kind == "subnet_tier" for n in ir.nodes) == 3
    assert sum(n.kind == "observability" for n in ir.nodes) == 1
    assert len({n.id for n in ir.nodes}) == len(ir.nodes)


def test_pattern_params_override_props(catalog: Catalog) -> None:
    ops = pattern_ops(blank(), catalog, "static_site", {"dns.domain": "docs.example.org"})
    ir = apply_ops(blank(), ops, catalog)
    assert next(n for n in ir.nodes if n.id == "dns").props["domain"] == "docs.example.org"


def test_tool_schemas_are_strict() -> None:
    tools = tool_definitions()
    assert len(tools) <= 20
    assert all(t["name"].startswith(("ir_", "engine_", "catalog_")) for t in tools)
    for tool in tools:
        assert tool["strict"] is True
        assert tool["description"].count(". ") >= 2, tool["name"]
        _check_objects(tool["input_schema"])
        Draft202012Validator.check_schema(tool["input_schema"])
        for example in tool.get("input_examples", []):
            Draft202012Validator(tool["input_schema"]).validate(example)
    named = {t["name"] for t in tools if t.get("input_examples")}
    assert {"ir_add_node", "ir_connect", "ir_apply_pattern"} <= named


def _check_objects(schema: Any) -> None:
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            assert schema["additionalProperties"] is False
            # Every parameter is required, so no optional or union limits apply.
            assert sorted(schema["required"]) == sorted(schema["properties"])
        for value in schema.values():
            _check_objects(value)
    elif isinstance(schema, list):
        for value in schema:
            _check_objects(value)


def kv(**values: object) -> list[dict[str, str]]:
    return [{"key": k, "value": str(v)} for k, v in values.items()]


def test_a_value_the_design_refuses_is_a_tool_error_not_a_crash(catalog: Catalog) -> None:
    """Found live: a model sent a 300-character decision. The turn must go on, and the model
    must hear what to fix."""
    space = Workspace(blank(), catalog)
    given = {"topic": "Region", "choice": "x" * 300, "why": "Data residency.", "alternatives": []}
    result = space.run("ir_record_decision", given)
    assert result.is_error and space.calls_valid == [True]
    assert "choice" in result.content and "200" in result.content
    assert space.ir.decisions == []


def test_length_limits_are_stated_to_the_model() -> None:
    tool = next(t for t in tool_definitions() if t["name"] == "ir_record_decision")
    fields = tool["input_schema"]["properties"]
    assert "200 characters" in fields["choice"]["description"]
    assert "2000 characters" in fields["why"]["description"]


def test_editing_through_tools(catalog: Catalog) -> None:
    space = Workspace(blank(), catalog)
    body, failed = run(
        space,
        "ir_set_requirements",
        {"patch": kv(availability_target_pct=99.9, compliance='["privacy_act_au"]')},
    )
    assert not failed, body
    assert space.ir.requirements.compliance == ["privacy_act_au"]
    body, failed = run(
        space,
        "ir_add_node",
        {"id": "orders", "kind": "nosql_database", "name": "Orders", "parent": "", "props": []},
    )
    assert not failed and body["added"] == "orders"
    body, failed = run(
        space,
        "ir_update_node",
        {"id": "orders", "name": "", "parent": "", "props": [], "usage": kv(storage_gb=50)},
    )
    assert not failed, body
    assert space.ir.nodes[0].usage == {"storage_gb": 50}
    assert len(space.ops) == 3


def test_string_props_stay_strings(catalog: Catalog) -> None:
    space = Workspace(blank(), catalog)
    run(space, "ir_apply_pattern", {"pattern_id": "static_site", "params": []})
    body, failed = run(
        space,
        "ir_add_node",
        {"id": "", "kind": "kubernetes", "name": "K", "parent": "nowhere", "props": []},
    )
    assert failed
    run(space, "ir_apply_pattern", {"pattern_id": "hub_and_spoke", "params": []})
    body, failed = run(
        space,
        "ir_add_node",
        {
            "id": "k",
            "kind": "kubernetes",
            "name": "K",
            "parent": "app",
            "props": kv(version="1.36", min_nodes=3),
        },
    )
    assert not failed, body
    assert space.ir.nodes[-1].props == {"version": "1.36", "min_nodes": 3}


def test_a_rejected_call_changes_nothing_and_says_why(catalog: Catalog) -> None:
    space = Workspace(blank(), catalog)
    body, failed = run(
        space,
        "ir_add_node",
        {"id": "x", "kind": "mainframe", "name": "X", "parent": "", "props": []},
    )
    assert failed and "mainframe" in body["error"]
    assert space.ir == blank() and not space.ops
    assert run(space, "ir_delete_everything", {})[1]
    assert run(space, "ir_add_node", {"id": "x"})[1]  # schema-invalid input is refused
    assert space.calls_valid == [True, False, False]


def test_engine_tools_report_only_engine_numbers(catalog: Catalog) -> None:
    space = Workspace(blank(), catalog)
    run(space, "ir_apply_pattern", {"pattern_id": "serverless_api", "params": []})
    cost, failed = run(space, "engine_get_cost", {"cloud": "aws"})
    assert not failed and cost["currency"] == "USD"
    assert cost["label"].startswith("list-price estimate")
    assert float(cost["totals"]["on_demand"]) >= 0
    azure, _ = run(space, "engine_get_cost", {"cloud": "azure"})
    assert azure["cloud"] == "azure" and float(azure["totals"]["on_demand"]) > 0
    assert azure["totals"] != cost["totals"]
    azure_sla, _ = run(space, "engine_get_availability", {"cloud": "azure"})
    # Cosmos DB serverless publishes no SLA, so the engine gives no composite figure.
    assert azure_sla["cloud"] == "azure" and azure_sla["composite_pct"] is None
    availability, _ = run(space, "engine_get_availability", {"cloud": "aws"})
    assert availability["composite_pct"]
    review, _ = run(space, "engine_get_review", {})
    assert set(review) >= {"high", "medium", "low", "findings"}
    compare, _ = run(space, "engine_compare_clouds", {})
    assert compare["aws"]["available"] and compare["azure"]["available"]
    assert compare["azure"]["monthly"] == azure["totals"]
    # Google Cloud answers for availability; its cost says why there is none.
    assert compare["gcp"]["available"] and "composite_pct" in compare["gcp"]
    assert compare["gcp"]["monthly"] is None
    assert "Cloud Billing API key" in compare["gcp"]["no_prices"]
    cost, _ = run(space, "engine_get_cost", {"cloud": "gcp"})
    assert not cost["available"] and "Cloud Billing API key" in cost["reason"]


def test_catalog_search(catalog: Catalog) -> None:
    space = Workspace(blank(), catalog)
    found, _ = run(space, "catalog_search", {"query": "postgres database"})
    assert "sql_database" in [k["kind"] for k in found["kinds"]]
    found, _ = run(space, "catalog_search", {"query": "static site"})
    assert "static_site" in [p["id"] for p in found["patterns"]]
    nothing, _ = run(space, "catalog_search", {"query": "quantum annealer"})
    assert nothing["kinds"] == [] and "open decision" in nothing["note"]


def test_diff_describes_the_turn(catalog: Catalog) -> None:
    space = Workspace(blank(), catalog)
    run(space, "ir_apply_pattern", {"pattern_id": "static_site", "params": []})
    run(space, "ir_set_placement", {"patch": kv(zones=3)})
    lines = changes(blank(), space.ir)
    assert "added site (static_site)" in lines
    assert "connected cdn to site" in lines
    assert "placement zones: 2 -> 3" in lines
