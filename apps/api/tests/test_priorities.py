"""Design priority profiles (brief section 13). Covers FR-01 priorities and re-ranking."""

from collections.abc import Iterator
from itertools import permutations
from pathlib import Path
from typing import Any, get_args

import pytest
from cloudforge import export_api
from cloudforge.agent.context import system_blocks
from cloudforge.availability.engine import assess
from cloudforge.catalog.loader import Catalog
from cloudforge.generate.bundle import CLOUDS, build
from cloudforge.generate.pipeline import StepResult
from cloudforge.ir.models import ArchitectureIR, PriorityProfile
from cloudforge.ir.ops import OpList, apply_ops
from cloudforge.ir.validate import validate_graph
from cloudforge.main import app
from cloudforge.priorities import blockers, load_profiles, plan
from cloudforge.projects import get_store
from cloudforge.review.engine import load_rules, review
from cloudforge.store import Store
from fastapi.testclient import TestClient

GOLDEN = Path(__file__).parent / "golden"
DESIGNS = sorted(p.stem for p in GOLDEN.glob("*.json"))
PROFILES = get_args(PriorityProfile)
ORDER = {"low": 0, "medium": 1, "high": 2}


def design(name: str, **requirements: Any) -> ArchitectureIR:
    ir = ArchitectureIR.model_validate_json((GOLDEN / f"{name}.json").read_text("utf-8"))
    for key, value in requirements.items():
        setattr(ir.requirements, key, value)
    return ir


def applied(ir: ArchitectureIR, catalog: Catalog, ranking: list[str]) -> ArchitectureIR:
    return apply_ops(ir, OpList.validate_python(plan(ir, catalog, ranking).ops), catalog)


def props(ir: ArchitectureIR, catalog: Catalog, kind: str) -> dict[str, Any]:
    node = next(n for n in ir.nodes if n.kind == kind)
    return catalog.resolve_props(kind, node.props)


def weakened() -> ArchitectureIR:
    """The golden three-tier design with its availability choices undone."""
    ir = design("three_tier")
    ir.placement.zones = 2
    for node in ir.nodes:
        if node.id == "db":
            node.props["multi_zone"] = False
        if node.id == "nat":
            node.props["per_zone"] = False
        if node.id == "web":
            node.props |= {"min_instances": 1, "max_instances": 1}
    return ir


def test_there_are_six_profiles(catalog: Catalog) -> None:
    assert set(load_profiles(catalog)) == set(PROFILES)


def test_a_profile_never_lowers_a_rule(catalog: Catalog) -> None:
    base = load_rules(catalog.root / "rules" / "review.yaml")
    for profile in load_profiles(catalog).values():
        for rule_id, severity in profile.severity.items():
            assert ORDER[severity] >= ORDER[base[rule_id].severity], (profile.id, rule_id)
        assert set(profile.blockers) <= set(base)


def test_a_profile_never_turns_a_protection_off(catalog: Catalog) -> None:
    protections = {"point_in_time_recovery", "versioning", "require_auth"}
    for profile in load_profiles(catalog).values():
        for change in profile.changes:
            assert not any(change.set.get(p) is False for p in protections), profile.id
            assert "backup_retention_days" not in change.set, profile.id


@pytest.mark.parametrize("name", DESIGNS)
@pytest.mark.parametrize("profile", PROFILES)
def test_every_golden_design_stays_valid_and_generates(
    catalog: Catalog, name: str, profile: str
) -> None:
    ir = design(name)
    result = applied(ir, catalog, [profile])
    assert result.requirements.priorities == [profile]
    assert validate_graph(result, catalog) == validate_graph(ir, catalog)
    for cloud in CLOUDS:
        assert build(cloud, result, catalog)


@pytest.mark.parametrize("name", DESIGNS)
def test_applying_a_ranking_twice_changes_nothing_more(catalog: Catalog, name: str) -> None:
    for ranking in permutations(PROFILES, 2):
        once = applied(design(name), catalog, list(ranking))
        assert plan(once, catalog, list(ranking)).ops == [], ranking


@pytest.mark.parametrize("name", DESIGNS)
@pytest.mark.parametrize("profile", PROFILES)
def test_each_golden_design_changes_as_its_profile_specifies(
    catalog: Catalog, name: str, profile: str
) -> None:
    """The done-when check of brief section 13, read from the profile files themselves."""
    spec = load_profiles(catalog)[profile]
    before = design(name)
    after = applied(before, catalog, [profile])
    target = before.requirements.availability_target_pct
    for change in spec.changes:
        limit = change.when_target_below
        if limit is not None and (target is None or target >= limit):
            continue
        for node in (n for n in after.nodes if n.kind == change.kind):
            now = catalog.resolve_props(node.kind, node.props)
            for prop, value in change.set.items():
                assert now[prop] == value, (node.id, prop)
            for prop, least in change.at_least.items():
                assert now[prop] >= least, (node.id, prop)
    if spec.zones_at_least:
        assert after.placement.zones >= spec.zones_at_least
    if spec.dr_strategy_at_least:
        ladder = list(get_args(type(before.placement).model_fields["dr_strategy"].annotation))
        assert ladder.index(after.placement.dr_strategy) >= ladder.index(spec.dr_strategy_at_least)
        assert after.placement.dr_region not in (None, after.placement.primary_region)


def test_availability_first(catalog: Catalog) -> None:
    result = applied(weakened(), catalog, ["availability_first"])
    assert result.placement.zones == 3
    assert props(result, catalog, "sql_database")["multi_zone"] is True
    assert props(result, catalog, "nat_egress")["per_zone"] is True
    group = props(result, catalog, "vm_group")
    assert group["min_instances"] >= 2 and group["max_instances"] >= group["min_instances"]


def test_recovery_first(catalog: Catalog) -> None:
    result = applied(design("three_tier"), catalog, ["recovery_first"])
    assert result.placement.dr_strategy == "pilot_light"
    assert result.placement.dr_region not in (None, result.placement.primary_region)
    assert props(result, catalog, "sql_database")["backup_retention_days"] == 35


def test_recovery_first_does_not_lower_a_stronger_strategy(catalog: Catalog) -> None:
    ir = design("three_tier")
    ir.placement.dr_strategy = "warm_standby"
    ir.placement.dr_region = "au_southeast"
    assert applied(ir, catalog, ["recovery_first"]).placement.dr_strategy == "warm_standby"


def test_security_first_adds_a_key(catalog: Catalog) -> None:
    ir = design("three_tier")
    ir.nodes = [n for n in ir.nodes if n.kind != "kms_key"]
    result = applied(ir, catalog, ["security_first"])
    assert sum(n.kind == "kms_key" for n in result.nodes) == 1


def test_cost_first_uses_one_zone_database_only_when_the_target_allows(catalog: Catalog) -> None:
    relaxed = applied(design("three_tier", availability_target_pct=99.0), catalog, ["cost_first"])
    strict = applied(design("three_tier", availability_target_pct=99.95), catalog, ["cost_first"])
    assert props(relaxed, catalog, "nat_egress")["per_zone"] is False
    assert props(relaxed, catalog, "sql_database")["multi_zone"] is False
    assert props(strict, catalog, "sql_database")["multi_zone"] is True


def test_rank_decides_a_conflict_and_records_it(catalog: Catalog) -> None:
    ir = design("three_tier", availability_target_pct=99.0)
    first = applied(ir, catalog, ["cost_first", "availability_first"])
    second = applied(ir, catalog, ["availability_first", "cost_first"])
    assert props(first, catalog, "nat_egress")["per_zone"] is False
    assert props(second, catalog, "nat_egress")["per_zone"] is True
    added = second.decisions[len(ir.decisions) :]
    assert any("per_zone" in d.topic and "cost" in d.why.lower() for d in added)


def test_ranking_changes_review_severity(catalog: Catalog) -> None:
    ir = design("three_tier", data_classification="confidential")
    ir.nodes = [n for n in ir.nodes if n.kind != "kms_key"]

    def severity(priorities: list[PriorityProfile]) -> str:
        ir.requirements.priorities = priorities
        found = review(ir, catalog, assess(ir, catalog, None, "aws"), None).findings
        return next(f.severity for f in found if f.rule_id == "CO04")

    assert severity([]) == "low"
    assert severity(["security_first"]) == "high"


def test_blockers_only_apply_when_ranked(catalog: Catalog) -> None:
    ir = design("three_tier", rpo_minutes=None, rto_minutes=None)
    found = review(ir, catalog, assess(ir, catalog, None, "aws"), None)
    assert blockers(found.findings, catalog, []) == []
    assert "RE07" in [f.rule_id for f in blockers(found.findings, catalog, ["recovery_first"])]


def test_the_agent_is_told_what_the_ranking_means(catalog: Catalog) -> None:
    plain = system_blocks(catalog)
    ranked = system_blocks(catalog, ["security_first", "cost_first"])
    assert ranked[0] == plain[0]  # the cached block does not change
    text = ranked[1]["text"]
    assert text.index("Security first") < text.index("Cost first")


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    store = Store(tmp_path / "p.db")
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app)


def project(client: TestClient, ir: ArchitectureIR) -> str:
    body = {"name": "p", "ir": ir.model_dump(mode="json", by_alias=True)}
    return str(client.post("/v1/projects", json=body).json()["id"])


def test_preview_shows_the_effect_without_saving(client: TestClient) -> None:
    pid = project(client, weakened())
    body = {"priorities": ["availability_first"], "cloud": "aws"}
    preview = client.post(f"/v1/projects/{pid}/priorities/preview", json=body).json()
    assert preview["changes"] and preview["base_version"] == 1
    assert float(preview["after"]["monthly_usd"]) > float(preview["before"]["monthly_usd"])
    assert preview["not_covered"]
    assert client.get(f"/v1/projects/{pid}").json()["version"] == 1

    accept = {"priorities": ["availability_first"], "base_version": 1}
    state = client.post(f"/v1/projects/{pid}/priorities/apply", json=accept).json()
    assert state["version"] == 2 and state["ir"]["placement"]["zones"] == 3
    assert client.post(f"/v1/projects/{pid}/priorities/apply", json=accept).status_code == 409


def test_preview_works_for_a_region_without_prices(client: TestClient) -> None:
    abroad = design("three_tier")
    abroad.placement.primary_region = "sg_central"
    pid = project(client, abroad)
    body = {"priorities": ["cost_first"], "cloud": "gcp"}
    preview = client.post(f"/v1/projects/{pid}/priorities/preview", json=body).json()
    assert preview["before"]["monthly_usd"] is None
    assert any("not checked" in note for note in preview["not_covered"])


@pytest.mark.parametrize("ranking", [["nope"], ["cost_first", "cost_first"], list(PROFILES[:4])])
def test_a_bad_ranking_is_refused(client: TestClient, ranking: list[str]) -> None:
    pid = project(client, design("three_tier"))
    body = {"priorities": ranking, "cloud": "aws"}
    assert client.post(f"/v1/projects/{pid}/priorities/preview", json=body).status_code == 422


def test_blockers_stop_an_export(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export_api, "run_pipeline", lambda f, r: [StepResult("fmt", 0, "")])
    ir = design("three_tier", rpo_minutes=None, rto_minutes=None, priorities=["recovery_first"])
    response = client.post(f"/v1/projects/{project(client, ir)}/export")
    assert response.status_code == 409
    assert "rpo_minutes" in response.text
