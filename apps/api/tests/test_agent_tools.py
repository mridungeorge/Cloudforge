"""The architect's tools (brief section 5). Covers FR-02 and FR-04."""

import json
import re
from typing import Any

import pytest
import yaml
from cloudforge.agent.context import system_blocks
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
    space = Workspace(space.ir, catalog)  # the next turn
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
    assert compare["gcp"]["available"] and "composite_pct" in compare["gcp"]
    cost, _ = run(space, "engine_get_cost", {"cloud": "gcp"})
    assert compare["gcp"]["monthly"] == cost["totals"]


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


def test_a_harmless_formatting_slip_is_repaired_before_the_schema_check(catalog: Catalog) -> None:
    """Smaller models send a list as JSON text, or a number or list where text is expected."""
    space = Workspace(blank(), catalog)
    slips: list[Any] = [
        '[{"key": "availability_target_pct", "value": "99.9"}]',
        [{"key": "priorities", "value": ["cost_first"]}, {"key": "rto_minutes", "value": 60}],
        [{"key": "budget_monthly_usd", "value": None}],
        [{"key": "compliance", "value": "privacy_act_au, essential_eight"}],
    ]
    for patch in slips:
        body, failed = run(space, "ir_set_requirements", {"patch": patch})
        assert not failed, body
    needs = space.ir.requirements
    assert needs.priorities == ["cost_first"] and needs.rto_minutes == 60
    assert space.calls_valid == [True] * 4
    assert needs.compliance == ["privacy_act_au", "essential_eight"]


def test_a_left_out_field_that_may_be_empty_is_filled_in(catalog: Catalog) -> None:
    space = Workspace(blank(), catalog)
    assert not run(space, "ir_apply_pattern", {"pattern_id": "static_site"})[1]
    renamed = {"id": "site", "name": "Docs"}
    assert not run(space, "ir_update_node", renamed)[1]
    quoted = '[{"key": "priorities", "value": "["cost_first"]"}]'
    assert not run(space, "ir_set_requirements", {"patch": quoted})[1]
    assert space.ir.requirements.priorities == ["cost_first"]
    assert run(space, "ir_add_node", {"kind": "queue"})[1]  # a component needs a name


def test_repair_never_guesses(catalog: Catalog) -> None:
    space = Workspace(blank(), catalog)
    assert run(space, "ir_set_requirements", {"patch": "make it cheap"})[1]
    assert run(space, "ir_set_requirements", {"patch": [], "extra": 1})[1]
    assert run(space, "ir_set_requirements", {})[1]
    assert space.ir == blank() and space.calls_valid == [False, False, False]


def test_the_model_is_told_every_framework_id_and_pattern(catalog: Catalog) -> None:
    controls = yaml.safe_load((catalog.root / "compliance" / "controls.yaml").read_text("utf-8"))
    described = tool_definitions()[0]["description"]
    assert all(framework in described for framework in controls["frameworks"])
    prompt = system_blocks(catalog)[0]["text"]
    for pattern in load_patterns(catalog.root).values():
        assert f"- {pattern.id}: {pattern.use_when}" in prompt


def test_a_misplaced_pattern_param_says_what_is_allowed(catalog: Catalog) -> None:
    given = {"pattern_id": "static_site", "params": [{"key": "primary_region", "value": "x"}]}
    body, failed = run(Workspace(blank(), catalog), "ir_apply_pattern", given)
    assert failed and "cdn" in body["error"] and "ir_set_placement" in body["error"]


def _need(space: Workspace, value: str) -> bool:
    patch = [{"key": "availability_target_pct", "value": value}]
    return run(space, "ir_set_requirements", {"patch": patch})[1]


def test_the_model_cannot_lower_a_target_to_match_its_design(catalog: Catalog) -> None:
    space = Workspace(blank(), catalog)
    assert not _need(space, "99.9")
    assert _need(space, "99.83") and _need(space, "null")
    assert float(space.ir.requirements.availability_target_pct or 0) == 99.9
    assert not _need(space, "99.95")
    later = Workspace(space.ir, catalog)  # in a new turn the user may have asked for less
    assert not _need(later, "99.5")


def test_an_unknown_setting_is_answered_with_the_known_ones(catalog: Catalog) -> None:
    space = Workspace(blank(), catalog)
    wrong = [{"key": "encryption_at_rest", "value": "true"}]
    node = {"id": "db", "kind": "nosql_database", "name": "DB", "parent": "", "props": wrong}
    body, failed = run(space, "ir_add_node", node)
    assert failed and "encryption_at_rest" in body["error"]
    assert all(prop in body["error"] for prop in catalog.kinds["nosql_database"].props)
    patch = [{"key": "second_region", "value": "none"}]
    body, failed = run(space, "ir_set_requirements", {"patch": patch})
    assert failed and "second_region" in body["error"] and "rto_minutes" in body["error"]


def test_a_refused_component_comes_with_its_catalog_entry(catalog: Catalog) -> None:
    space = Workspace(blank(), catalog)
    run(space, "ir_apply_pattern", {"pattern_id": "container_platform", "params": []})
    node = {"id": "b", "kind": "backup_policy", "name": "Backups", "parent": "data", "props": []}
    body, failed = run(space, "ir_add_node", node)
    assert failed and body["component"]["parent"] == ["top level"]
    assert "sql_database" in body["component"]["connects_to"]
    assert not run(space, "ir_add_node", node | {"parent": "none", "kind": "backup_policy\n"})[1]
    edge = {"protocol": "tcp", "port": 443, "exposure": "private", "data_gb_month": 0}
    body, failed = run(space, "ir_connect", {"source": "b", "target": "svc", **edge})
    assert failed and "sql_database" in body["source_connects_to"]


def test_refused_requirements_come_with_the_allowed_values(catalog: Catalog) -> None:
    patch = [{"key": "priorities", "value": '["Availability"]'}]
    body, failed = run(Workspace(blank(), catalog), "ir_set_requirements", {"patch": patch})
    assert failed and "availability_first" in body["keys"] and "essential_eight" in body["keys"]


def test_a_pattern_is_not_laid_over_parts_added_in_the_same_turn(catalog: Catalog) -> None:
    space = Workspace(blank(), catalog)
    assert not run(space, "ir_apply_pattern", {"pattern_id": "static_site"})[1]
    built = space.ir
    answer, failed = run(space, "ir_apply_pattern", {"pattern_id": "serverless_api"})
    assert failed and "already" in str(answer) and space.ir == built
    # A later turn may extend the design with a pattern.
    assert not run(Workspace(built, catalog), "ir_apply_pattern", {"pattern_id": "event_pipeline"})[
        1
    ]


def test_an_unexpected_tool_failure_is_a_tool_error_not_a_crash(
    catalog: Catalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A crash ended the turn before its model calls were charged (security audit X-533d3f0577)."""
    space = Workspace(blank(), catalog)

    def broken(_: dict[str, Any]) -> dict[str, Any]:
        raise KeyError("a node the design does not have")

    monkeypatch.setattr(space, "_ir_record_decision", broken)
    given = {"topic": "Region", "choice": "Sydney", "why": "Data residency.", "alternatives": []}
    result = space.run("ir_record_decision", given)
    assert result.is_error and "the tool failed" in result.content
    assert "a node the design does not have" not in result.content


# -- advice: "what am I doing wrong", "why not this", "what are my options" (Decision 255)


def advised(catalog: Catalog) -> Workspace:
    ir = apply_ops(blank(), pattern_ops(blank(), catalog, "three_tier_web", {}), catalog)
    return Workspace(ir, catalog)


def called(space: Workspace, name: str, **given: object) -> dict[str, Any]:
    result = space.run(name, given)
    assert not result.is_error, result.content
    return dict(json.loads(result.content))


def test_asking_for_advice_never_changes_the_design(catalog: Catalog) -> None:
    space = advised(catalog)
    before = space.ir
    found = called(space, "engine_suggest", cloud="aws")
    assert found["changes"] and all(c["trade_offs"] or c["benefits"] for c in found["changes"])
    assert found["other_services"] and "no price" in found["other_services_note"]
    options = called(space, "engine_compare_options", cloud="aws")
    assert len(options["options"]) == 3 and "ops" not in options["options"][0]
    group = next(n for n in space.ir.nodes if n.kind == "vm_group")
    called(space, "engine_try_change", cloud="aws", id=group.id, action="remove", kind="", props=[])
    assert space.ir == before and space.ops == []


def test_why_not_is_answered_with_measured_figures(catalog: Catalog) -> None:
    space = advised(catalog)
    group = next(n for n in space.ir.nodes if n.kind == "vm_group")
    ask = {"cloud": "aws", "id": group.id, "action": "replace_kind", "props": []}
    tried = called(space, "engine_try_change", kind="container_service", **ask)
    # The difference is worked out by code, so the model can quote it and need not do the sum.
    assert re.fullmatch(
        r"USD \d+\.\d\d a month more, \d+% \(USD \d+\.\d\d to USD \d+\.\d\d\)", tried["cost"]
    )
    panel = called(space, "engine_suggest", cloud="aws")["changes"]
    same = next(c for c in panel if c["node_id"] == group.id and "containers" in c["title"])
    assert tried["cost"] == same["cost"]  # the chat and the Suggestions panel never disagree
    gone = ask | {"id": "backups", "action": "remove"}
    dropped = called(space, "engine_try_change", kind="", **gone)
    assert any("backup" in p.lower() for p in dropped["problems_it_causes"])
    refused = space.run("engine_try_change", ask | {"kind": "provider_service"})
    assert refused.is_error and "cannot be measured" in refused.content


def test_a_need_finds_services_on_every_cloud(catalog: Catalog) -> None:
    found = called(advised(catalog), "catalog_search", query="data warehouse for reports")
    assert found["needs"][0]["title"] == "Data warehouse"
    assert found["needs"][0]["gcp"] == ["bigquery"]


def test_environments_can_be_set_in_chat(catalog: Catalog) -> None:
    space = advised(catalog)
    environments = [{"id": "dev", "size": "small"}]
    called(space, "ir_set_environments", environments=environments, own_accounts=True)
    assert space.ir.environments[0].id == "dev" and space.ir.landing_zone
    again = [{"id": "prod", "size": "same"}]
    assert space.run("ir_set_environments", {"environments": again, "own_accounts": False}).is_error


def test_the_model_is_told_how_current_its_sources_are(catalog: Catalog) -> None:
    from cloudforge.agent.context import system_blocks

    text = system_blocks(catalog)[0]["text"]
    dates = text.rsplit("<data_dates>", 1)[1].split("</data_dates>")[0]
    for source in ("aws service list", "gcp service list", "ap-southeast-2 prices", "azure SLA"):
        assert source in dates


@pytest.mark.parametrize(
    ("message", "names"),
    [
        ("Can you confirm the price of Kinesis?", {"Amazon Kinesis"}),
        ("Would ECR or Azure Service Bus help?", {"Service Bus"}),
        ("we run a batch job and quick reports", set()),
    ],
)
def test_services_a_message_names_are_looked_up_by_code(
    catalog: Catalog, message: str, names: set[str]
) -> None:
    from cloudforge.agent.context import named_services

    found = {s["name"] for s in named_services(message, catalog)}
    assert found >= names and bool(found) == bool(names)


def test_the_model_sees_default_sizes_and_what_is_backed_up(catalog: Catalog) -> None:
    from cloudforge.agent.context import design_summary

    seen = json.loads(design_summary(advised(catalog).ir, catalog))
    database = next(n["id"] for n in seen["nodes"] if n["kind"] == "sql_database")
    assert seen["settings_in_full"][database]["memory_gb"] > 0
    assert database in seen["backed_up"]
    assert seen["advice"]["measured_changes"]


def test_a_firewall_is_described_as_attached_not_as_a_hop(catalog: Catalog) -> None:
    """Found live: the model called "waf -> cdn" a mistake in the order."""
    from cloudforge.agent.context import design_summary

    seen = json.loads(design_summary(advised(catalog).ir, catalog))
    assert "internet -> cdn https/443 public, filtered by waf" in seen["edges"]
    assert not [e for e in seen["edges"] if e.startswith(("waf ->", "internet -> waf"))]
    assert "right place" in seen["firewalls"][0]
