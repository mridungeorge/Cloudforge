"""Principles library (brief section 13). Covers FR-11."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.ops import OpList, apply_ops
from cloudforge.ir.validate import validate_graph
from cloudforge.library import load_library, plan_entry
from cloudforge.main import app
from cloudforge.projects_store import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient

GOLDEN = Path(__file__).parent / "golden"
DESIGNS = sorted(p.stem for p in GOLDEN.glob("*.json"))
# Every topic brief section 13 lists.
TOPICS = {
    "no_single_point_of_failure", "stateless_compute", "horizontal_scaling",
    "health_checks_and_degradation", "load_shedding", "multi_zone", "multi_region",
    "timeouts", "retries_with_backoff", "circuit_breaker", "bulkhead", "idempotency_keys",
    "queue_load_levelling", "dead_letter_queues", "cache_aside", "read_replicas", "cqrs",
    "sharding", "consistency_tradeoffs", "transactional_outbox", "backups_3_2_1",
    "immutable_backups", "dr_ladder", "restore_testing", "defence_in_depth", "zero_trust",
    "least_privilege", "encryption_everywhere", "secrets_in_a_vault", "audit_by_default",
    "immutable_infrastructure", "blue_green_and_canary", "strangler_migration",
    "golden_signals", "slos_and_error_budgets", "right_sizing", "autoscale_to_demand",
    "storage_lifecycle", "commitments",
}  # fmt: skip


def design(name: str) -> ArchitectureIR:
    return ArchitectureIR.model_validate_json((GOLDEN / f"{name}.json").read_text("utf-8"))


def applied(ir: ArchitectureIR, catalog: Catalog, ops: list[dict[str, Any]]) -> ArchitectureIR:
    return apply_ops(ir, OpList.validate_python(ops), catalog)


def test_the_library_covers_every_topic_in_the_brief(catalog: Catalog) -> None:
    entries = load_library(catalog)
    assert len(entries) >= 30
    assert set(entries) >= TOPICS
    assert {e.group for e in entries.values()} == {
        "availability", "resilience", "data", "recovery", "security", "operations", "cost",
    }  # fmt: skip
    for entry in entries.values():
        assert entry.clouds.aws and entry.clouds.azure and entry.clouds.gcp
        assert entry.applies or entry.in_practice


@pytest.mark.parametrize("name", DESIGNS)
def test_every_entry_applies_cleanly_and_only_once(catalog: Catalog, name: str) -> None:
    for entry in load_library(catalog).values():
        ir = design(name)
        after = applied(ir, catalog, plan_entry(ir, catalog, entry).ops)
        assert not validate_graph(after, catalog), entry.id
        assert any(d.topic == f"Principle: {entry.title}" for d in after.decisions)
        assert plan_entry(after, catalog, entry).ops == [], entry.id  # nothing left to do


@pytest.mark.parametrize("name", DESIGNS)
def test_no_entry_weakens_a_protection(catalog: Catalog, name: str) -> None:
    for entry in load_library(catalog).values():
        ir = design(name)
        after = applied(ir, catalog, plan_entry(ir, catalog, entry).ops)
        before_nodes = {n.id: catalog.resolve_props(n.kind, n.props) for n in ir.nodes}
        for node in after.nodes:
            if node.id not in before_nodes:
                continue
            now = catalog.resolve_props(node.kind, node.props)
            for prop, old in before_nodes[node.id].items():
                if isinstance(old, bool):
                    assert not (old and not now[prop]), (entry.id, node.id, prop)
                elif isinstance(old, int | float) and prop != "max_receive_count":
                    assert now[prop] >= old, (entry.id, node.id, prop)
        assert after.placement.zones >= ir.placement.zones


def test_placement_and_additions(catalog: Catalog) -> None:
    library = load_library(catalog)
    ir = design("serverless_api")
    assert ir.placement.zones == 2
    after = applied(ir, catalog, plan_entry(ir, catalog, library["multi_zone"]).ops)
    assert after.placement.zones == 3
    # No subnets in a serverless design: the cache is listed as not done, not forced in.
    plan = plan_entry(ir, catalog, library["cache_aside"])
    assert "Add Cache" not in plan.changes
    assert any("no place" in n for n in plan.not_covered)
    platform = design("container_platform")
    plan = plan_entry(platform, catalog, library["cache_aside"])
    added = next(op for op in plan.ops if op["op"] == "add_node")
    assert added["kind"] == "cache" and added["parent"] == "data"  # the data tier


def test_a_guidance_entry_records_a_decision_only(catalog: Catalog) -> None:
    ir = design("three_tier")
    plan = plan_entry(ir, catalog, load_library(catalog)["circuit_breaker"])
    assert [op["op"] for op in plan.ops] == ["record_decision"]
    assert plan.not_covered  # says what to do in code


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    store = Store(tmp_path / "p.db")
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app)


def test_preview_then_apply(client: TestClient) -> None:
    ir = design("serverless_api").model_dump(mode="json", by_alias=True)
    project = client.post("/v1/projects", json={"name": "p", "ir": ir}).json()["id"]
    listed = client.get("/v1/library").json()
    assert any(e["id"] == "multi_zone" for e in listed)
    preview = client.post(f"/v1/projects/{project}/library/multi_zone/preview", json={})
    assert preview.status_code == 200
    body = preview.json()
    assert "Placement: zones 2 -> 3" in body["changes"]
    stale = client.post(
        f"/v1/projects/{project}/library/multi_zone/apply",
        json={"base_version": body["base_version"] + 1},
    )
    assert stale.status_code == 409
    done = client.post(
        f"/v1/projects/{project}/library/multi_zone/apply",
        json={"base_version": body["base_version"]},
    )
    assert done.status_code == 200 and done.json()["ir"]["placement"]["zones"] == 3
    missing = client.post(f"/v1/projects/{project}/library/nope/preview", json={})
    assert missing.status_code == 404
