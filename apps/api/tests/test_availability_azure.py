"""Azure availability (brief section 11). Covers FR-09 and FR-10.

Composites are worked out by hand from the figures in the December 2026 Microsoft SLA.
"""

from decimal import Decimal
from pathlib import Path

import pytest
from cloudforge.availability.engine import assess, load_sla
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR

TESTS = Path(__file__).parent
D = Decimal


def design(name: str) -> ArchitectureIR:
    return ArchitectureIR.model_validate_json(
        (TESTS / "golden" / f"{name}.json").read_text("utf-8")
    )


@pytest.mark.parametrize(
    ("name", "composite"),
    [
        # 99.99 front door x 99.95 gateway x 99.99 VMs x 99.9 blob (DNS is 100)
        ("three_tier", D("99.830")),
        # 99.95 gateway x 99.95 apps x 99.9 topic x 99.9 queue
        ("container_platform", D("99.700")),
    ],
)
def test_composite_matches_the_hand_calculation(
    catalog: Catalog, name: str, composite: Decimal
) -> None:
    result = assess(design(name), catalog, cloud="azure")
    assert result.cloud == "azure"
    assert result.composite_pct == composite


def test_a_firewall_policy_is_not_a_separate_hop(catalog: Catalog) -> None:
    result = assess(design("three_tier"), catalog, cloud="azure")
    assert all(c.kind != "waf" for path in result.paths for c in path.components)
    assert any("firewall" in note for note in result.notes)


def test_serverless_cosmos_has_no_published_figure(catalog: Catalog) -> None:
    result = assess(design("serverless_api"), catalog, cloud="azure")
    assert result.composite_pct is None
    table = next(c for p in result.paths for c in p.components if c.node_id == "orders")
    assert table.availability_pct is None
    assert "provisioned throughput" in table.configuration


def test_a_cache_without_high_availability_has_no_figure(catalog: Catalog) -> None:
    ir = design("three_tier")
    next(n for n in ir.nodes if n.id == "cache").props["multi_zone"] = False
    result = assess(ir, catalog, cloud="azure")
    assert result.composite_pct is None


def test_every_figure_cites_a_microsoft_page(catalog: Catalog) -> None:
    sla = load_sla(catalog.root / "sla" / "azure.yaml")
    for entry in sla["services"].values():
        assert entry["url"].startswith("https://www.microsoft.com/licensing/")
    for key, entry in sla["recovery"].items():
        if key != "rto_floor_minutes":
            assert entry["url"].startswith("https://learn.microsoft.com/")


def test_recovery_uses_azure_figures(catalog: Catalog) -> None:
    result = assess(design("serverless_api"), catalog, cloud="azure")
    orders = next(r for r in result.recovery if r.node_id == "orders")
    assert orders.rpo_minutes == 2
    assert orders.source_url and "cosmos-db" in orders.source_url


def test_one_nat_gateway_is_reported_as_a_single_point(catalog: Catalog) -> None:
    result = assess(design("three_tier"), catalog, cloud="azure")
    assert any(p["node_id"] == "nat" for p in result.single_points_of_failure)
    assert not any(
        p["node_id"] == "nat"
        for p in assess(design("three_tier"), catalog).single_points_of_failure
    )
