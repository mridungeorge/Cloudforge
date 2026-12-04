"""Availability maths and review rules (brief sections 11 and 12). Covers FR-09 and FR-10."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from cloudforge.availability.engine import (
    assess,
    downtime_minutes,
    load_sla,
    parallel,
    request_paths,
    serial,
)
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.ops import OpList, apply_ops
from cloudforge.pricing.models import PriceBook
from cloudforge.review.engine import evaluate_design, load_rules

TESTS = Path(__file__).parent
D = Decimal


def golden(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((TESTS / "golden" / f"{name}.json").read_text("utf-8"))
    return data


def parse(doc: dict[str, Any]) -> ArchitectureIR:
    return ArchitectureIR.model_validate(doc)


@pytest.fixture(scope="module")
def book() -> PriceBook:
    path = TESTS / "fixtures" / "prices_ap-southeast-2.json"
    return PriceBook.model_validate_json(path.read_text("utf-8"))


def node(doc: dict[str, Any], node_id: str) -> dict[str, Any]:
    return next(n for n in doc["nodes"] if n["id"] == node_id)


def test_microsoft_serial_example() -> None:
    # Brief section 11: 99.95% x 99.9% x 99.9% gives 99.75%.
    result = serial([D("0.9995"), D("0.999"), D("0.999")]) * 100
    assert round(result, 2) == D("99.75")


def test_parallel_and_downtime() -> None:
    assert parallel([D("0.99"), D("0.99")]) == D("0.9999")
    assert downtime_minutes(D("99.9")) == D("43.8")


def test_composite_is_the_product_of_the_path(catalog: Catalog) -> None:
    result = assess(parse(golden("serverless_api")), catalog)
    path = next(p for p in result.paths if p.nodes == ["api", "handler", "orders"])
    # 99.95 x 99.95 x 99.99, rounded down
    assert path.composite_pct == D("99.890")
    assert result.composite_pct == min(p.composite_pct for p in result.paths if p.composite_pct)


def test_every_figure_has_a_source(catalog: Catalog) -> None:
    for path in assess(parse(golden("three_tier")), catalog).paths:
        for part in path.components:
            assert part.source_url and part.source_url.startswith("https://aws.amazon.com/")
    sla = load_sla(catalog.root / "sla" / "aws.yaml")
    assert all(v["url"] and v["basis"] for v in sla["services"].values())


def test_dns_is_part_of_the_path(catalog: Catalog) -> None:
    assert request_paths(parse(golden("three_tier")))[0][0] == "dns"


def test_no_sla_means_unknown_not_perfect(catalog: Catalog) -> None:
    doc = golden("three_tier")
    doc["placement"]["zones"] = 1  # a one-zone load balancer has no published figure
    result = assess(parse(doc), catalog)
    assert result.composite_pct is None
    assert result.meets_target is None
    assert any(p.weakest == "alb" for p in result.paths)


def test_cheapest_change_meets_the_target(catalog: Catalog, book: PriceBook) -> None:
    doc = golden("container_platform")
    doc["requirements"]["availability_target_pct"] = 99.5
    node(doc, "db")["props"]["multi_zone"] = False
    node(doc, "svc")["props"] = {"min_instances": 1}
    doc["requirements"]["availability_target_pct"] = 99.7
    result = assess(parse(doc), catalog, book)
    assert result.meets_target is False
    change = result.cheapest_change
    assert change and change.meets_target
    assert change.extra_usd_month is not None and change.extra_usd_month > 0
    fixed = apply_ops(parse(doc), OpList.validate_python(change.ops), catalog)
    assert assess(fixed, catalog).meets_target


def test_each_failing_path_gets_its_own_cheapest_change(catalog: Catalog, book: PriceBook) -> None:
    doc = golden("container_platform")
    node(doc, "db")["props"]["multi_zone"] = False
    node(doc, "svc")["props"] = {"min_instances": 1}
    doc["requirements"]["availability_target_pct"] = 99.7
    result = assess(parse(doc), catalog, book)
    for path in result.paths:
        if path.meets_target is not False:
            assert path.cheapest_change is None
            continue
        change = path.cheapest_change
        assert change is not None and change.composite_pct > (path.composite_pct or 0)
        fixed = assess(apply_ops(parse(doc), OpList.validate_python(change.ops), catalog), catalog)
        after = next(p for p in fixed.paths if p.nodes == path.nodes)
        assert after.composite_pct == change.composite_pct
        assert change.meets_target == after.meets_target


def test_recovery_checks(catalog: Catalog) -> None:
    doc = golden("serverless_api")
    doc["requirements"].update(rpo_minutes=15, rto_minutes=30)
    result = assess(parse(doc), catalog)
    orders = next(c for c in result.recovery if c.node_id == "orders")
    assert orders.rpo_met and orders.rpo_minutes == 5
    assert result.rto_met is False  # backup and restore takes hours
    node(doc, "orders")["props"] = {"point_in_time_recovery": False}
    orders = assess(parse(doc), catalog).recovery[0]
    assert orders.rpo_met is False and orders.rpo_minutes == 1440


def test_rule_set(catalog: Catalog) -> None:
    rules = load_rules(catalog.root / "rules" / "review.yaml")
    assert len(rules) >= 40
    assert {r.lens for r in rules.values()} == {
        "availability",
        "reliability",
        "confidentiality",
        "identity",
        "cost",
        "operations",
    }


def findings(doc: dict[str, Any], catalog: Catalog, book: PriceBook) -> set[tuple[str, str | None]]:
    _, _, result = evaluate_design(parse(doc), catalog, book)
    return {(f.rule_id, f.node_id) for f in result.findings}


def test_brief_example_findings(catalog: Catalog, book: PriceBook) -> None:
    doc = golden("three_tier")
    node(doc, "db")["props"] = {"multi_zone": False}
    node(doc, "nat")["props"] = {"per_zone": False}
    doc["requirements"]["budget_monthly_usd"] = 100
    doc["nodes"] = [n for n in doc["nodes"] if n["id"] not in ("waf", "monitoring")]
    doc["edges"] = [e for e in doc["edges"] if "waf" not in (e["from"], e["to"])]
    doc["edges"].append(
        {"from": "internet", "to": "cdn", "protocol": "https", "port": 443, "exposure": "public"}
    )
    found = findings(doc, catalog, book)
    for expected in (("AV01", "db"), ("AV08", "nat"), ("CO03", "cdn"), ("CS01", None),
                     ("OP01", None), ("RE01", "assets")):  # fmt: skip
        assert expected in found, expected


@pytest.mark.parametrize("name", ["three_tier", "serverless_api", "container_platform"])
def test_every_suggested_fix_applies(name: str, catalog: Catalog, book: PriceBook) -> None:
    doc = golden(name)
    doc["project"]["environment"] = "dev"
    doc["requirements"].update(availability_target_pct=99.99, requests_per_second_peak=5000)
    for entry in doc["nodes"]:
        if entry["kind"] in ("vm_group", "container_service"):
            entry["props"] = {"min_instances": 1, "max_instances": 1}
        if entry["kind"] in ("sql_database", "cache"):
            entry.setdefault("props", {}).update(multi_zone=False)
    _, _, result = evaluate_design(parse(doc), catalog, book)
    fixes = [f for f in result.findings if f.fix]
    assert fixes
    for finding in fixes:
        apply_ops(parse(doc), OpList.validate_python(finding.fix), catalog)


def test_empty_design(catalog: Catalog, book: PriceBook) -> None:
    doc = golden("three_tier")
    doc["nodes"], doc["edges"] = [], []
    cost, availability, result = evaluate_design(parse(doc), catalog, book)
    assert availability.composite_pct is None
    assert cost is not None
