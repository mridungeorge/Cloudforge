"""The Infracost cross-check: a usage file from the engine's own usage values, and a per-node
comparison that fails on a gap above 10% (brief sections 10 and 12). Covers NFR-07.

Infracost itself needs a network connection and an API key, so `python tasks.py infracost` runs
it on the golden designs when INFRACOST_API_KEY is set; these tests use its JSON shape."""

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml
from cloudforge.catalog.loader import Catalog
from cloudforge.engines_api import price_book
from cloudforge.ir.models import ArchitectureIR
from cloudforge.pricing import crosscheck as cc
from cloudforge.pricing.engine import estimate
from cloudforge.pricing.models import PriceBook

GOLDEN = Path(__file__).resolve().parent / "golden"


@pytest.fixture
def three_tier() -> ArchitectureIR:
    return ArchitectureIR.model_validate_json((GOLDEN / "three_tier.json").read_text("utf-8"))


def book(ir: ArchitectureIR, catalog: Catalog) -> PriceBook:
    found = price_book(ir, catalog)
    assert found is not None
    return found


def node_total(ir: ArchitectureIR, catalog: Catalog, node: str) -> Decimal:
    engine = estimate(ir, catalog, book(ir, catalog))
    lines = [line.on_demand or Decimal(0) for line in engine.lines if line.node_id == node]
    return sum(lines, Decimal(0))


def infracost(costs: dict[str, str], total: str = "0") -> dict[str, Any]:
    """Infracost's breakdown JSON, reduced to the fields the check reads."""
    resources = [
        {"name": f'module.x.aws_thing.this["{node}"]', "monthlyCost": cost}
        for node, cost in costs.items()
    ]
    return {"totalMonthlyCost": total, "projects": [{"breakdown": {"resources": resources}}]}


def test_the_usage_file_carries_the_engines_usage(
    three_tier: ArchitectureIR, catalog: Catalog
) -> None:
    usage = yaml.safe_load(cc.usage_file(three_tier, catalog, "aws"))
    assert usage["version"] == "0.1"
    found = usage["resource_usage"]
    group = found['module.compute.aws_autoscaling_group.this["web"]']
    web = next(n for n in three_tier.nodes if n.id == "web")
    assert group["instances"] == catalog.resolve_usage("vm_group", web.usage)["avg_instances"]
    assert 'module.data.aws_s3_bucket.this["assets"]' in found
    assert 'module.edge.aws_cloudfront_distribution.this["cdn"]' in found


def test_matching_prices_pass(three_tier: ArchitectureIR, catalog: Catalog) -> None:
    db = node_total(three_tier, catalog, "db")
    report = infracost({"db": str(db * Decimal("1.05"))})
    check = cc.compare(
        three_tier, "aws", estimate(three_tier, catalog, book(three_tier, catalog)), report
    )
    row = next(r for r in check.rows if r.node_id == "db")
    assert row.compared and row.gap is not None and row.gap < cc.GAP
    assert check.failures == []


def test_a_gap_over_ten_percent_fails(three_tier: ArchitectureIR, catalog: Catalog) -> None:
    db = node_total(three_tier, catalog, "db")
    report = infracost({"db": str(db * Decimal("1.25"))})
    engine = estimate(three_tier, catalog, book(three_tier, catalog))
    check = cc.compare(three_tier, "aws", engine, report)
    assert [r.node_id for r in check.failures] == ["db"]
    assert "OVER 10%" in check.report()


def test_kinds_priced_from_assumptions_are_shown_not_compared(
    three_tier: ArchitectureIR, catalog: Catalog
) -> None:
    report = infracost({"alb": "1.00", "nat": "1.00"})
    engine = estimate(three_tier, catalog, book(three_tier, catalog))
    rows = {r.node_id: r for r in cc.compare(three_tier, "aws", engine, report).rows}
    assert not rows["alb"].compared and "no usage key" in rows["alb"].reason
    assert not rows["cache"].compared and rows["cache"].reason == "Infracost does not price it"


def test_without_a_key_the_step_does_not_run(
    three_tier: ArchitectureIR, catalog: Catalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("INFRACOST_API_KEY", raising=False)
    assert cc.crosscheck({}, three_tier, catalog, "aws") is None


def test_the_step_reports_a_gap(
    three_tier: ArchitectureIR, catalog: Catalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INFRACOST_API_KEY", "test-only")
    db = node_total(three_tier, catalog, "db")
    monkeypatch.setattr(cc, "run_infracost", lambda *a: infracost({"db": str(db * 2)}))
    step = cc.crosscheck({}, three_tier, catalog, "aws")
    assert step is not None and step.name == "cost-crosscheck" and not step.passed
