"""The simulate panel's engine: path trace, failure drill and load slider (brief section 7).
Covers FR-12."""

import json
from decimal import Decimal
from pathlib import Path

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.main import app
from cloudforge.simulate import simulate
from fastapi.testclient import TestClient

GOLDEN = Path(__file__).parent / "golden"


def design(name: str) -> ArchitectureIR:
    return ArchitectureIR.model_validate_json((GOLDEN / f"{name}.json").read_text("utf-8"))


def test_paths_trace_each_hop_with_its_sla(catalog: Catalog) -> None:
    found = simulate(design("three_tier"), catalog)
    assert found.paths
    for path in found.paths:
        assert path.entry == path.hops[0].node_id
        assert all(h.availability_pct is not None or h.note for h in path.hops)
        assert path.survives  # nothing failed yet


def test_a_failed_node_breaks_the_paths_through_it(catalog: Catalog) -> None:
    ir = design("three_tier")
    baseline = simulate(ir, catalog)
    target = baseline.paths[0].hops[-1].node_id
    found = simulate(ir, catalog, failed_nodes=[target])
    for path in found.paths:
        assert path.survives == (target not in [h.node_id for h in path.hops])
    assert target in found.failed


def test_a_zone_failure_takes_out_single_zone_components(catalog: Catalog) -> None:
    ir = design("three_tier")
    ir.placement.zones = 1
    found = simulate(ir, catalog, failed_zone=True)
    assert not any(p.survives for p in found.paths if any(
        h.kind in ("vm_group", "sql_database") for h in p.hops
    ))  # fmt: skip
    ir.placement.zones = 3
    sturdy = simulate(ir, catalog, failed_zone=True)
    sturdy_failed = set(sturdy.failed)
    assert all(n.id not in sturdy_failed for n in ir.nodes if n.kind in ("cdn", "dns_zone"))


def test_more_load_means_more_instances_and_cost(catalog: Catalog) -> None:
    ir = design("three_tier")
    base = simulate(ir, catalog)
    busy = simulate(ir, catalog, load_factor=Decimal(4))
    assert base.monthly_usd is not None and busy.monthly_usd is not None
    assert busy.monthly_usd > base.monthly_usd
    pairs = {s.node_id: s for s in base.scaling}
    assert pairs and any(s.instances > pairs[s.node_id].instances for s in busy.scaling)
    assert all(s.instances <= s.max_instances for s in busy.scaling)
    assert any(s.at_max for s in simulate(ir, catalog, load_factor=Decimal(1000)).scaling)


def test_the_route_answers_the_panel() -> None:
    client = TestClient(app)
    ir = json.loads((GOLDEN / "three_tier.json").read_text("utf-8"))
    found = client.post(
        "/v1/engines/simulate?cloud=azure",
        json={"ir": ir, "failed_zone": True, "load_factor": "2"},
    )
    assert found.status_code == 200, found.text
    assert found.json()["cloud"] == "azure" and found.json()["paths"]
    bad = client.post("/v1/engines/simulate", json={"ir": ir, "failed_nodes": ["ghost"]})
    assert bad.status_code == 422


def test_unknown_nodes_and_bad_factors_are_refused(catalog: Catalog) -> None:
    with pytest.raises(ValueError, match="ghost"):
        simulate(design("three_tier"), catalog, failed_nodes=["ghost"])
    with pytest.raises(ValueError, match="load"):
        simulate(design("three_tier"), catalog, load_factor=Decimal(0))
