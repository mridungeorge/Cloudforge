"""Parts that plug into any design as a module of their own (Decision 256)."""

import json
from pathlib import Path
from typing import Any

import pytest
from cloudforge.availability.engine import assess
from cloudforge.blueprint.archify import diagrams
from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.sizes import addon_size
from cloudforge.generate.addons import _BASE, _PROPS, KINDS, generate
from cloudforge.generate.bundle import build
from cloudforge.generate.common import GenerationError
from cloudforge.ir.models import ArchitectureIR
from cloudforge.pricing.engine import estimate
from cloudforge.pricing.models import load_book

HERE = Path(__file__).parent
CLOUDS = ("aws", "azure", "gcp")


def design(**change: Any) -> ArchitectureIR:
    raw = json.loads((HERE / "addons" / "addons.json").read_text("utf-8"))
    return ArchitectureIR.model_validate(raw | change)


@pytest.mark.parametrize("cloud", CLOUDS)
@pytest.mark.parametrize("name", ["three_tier", "container_platform", "serverless_api"])
def test_a_design_without_one_is_generated_exactly_as_before(
    catalog: Catalog, cloud: str, name: str
) -> None:
    text = (HERE / "golden" / f"{name}.json").read_text("utf-8")
    ir = ArchitectureIR.model_validate_json(text)
    assert generate(cloud, ir, catalog) == _BASE[cloud](ir, catalog)


@pytest.mark.parametrize("cloud", CLOUDS)
def test_adding_one_adds_files_and_touches_only_the_test_and_the_readme(
    catalog: Catalog, cloud: str
) -> None:
    ir = design()
    ids = {n.id for n in ir.nodes if n.kind in KINDS}
    rest = ir.model_copy(
        update={
            "nodes": [n for n in ir.nodes if n.id not in ids],
            "edges": [e for e in ir.edges if not {e.from_, e.to} & ids],
        }
    )
    before, after = generate(cloud, rest, catalog), generate(cloud, ir, catalog)
    changed = {n for n in before if after[n] != before[n]}
    allowed = {"infra/envs/prod/tests/plan.tftest.hcl", "infra/README.md"}
    if cloud == "aws":  # the VPN needs the network's route tables
        allowed.add("infra/modules/network/outputs.tf")
        assert after["infra/modules/network/outputs.tf"].startswith(
            before["infra/modules/network/outputs.tf"]
        )
    assert changed <= allowed
    assert "infra/envs/prod/addons.tf" in after


def test_search_on_aws_needs_a_network_with_two_zones(catalog: Catalog) -> None:
    placement = {"primary_region": "au_east", "zones": 1}
    with pytest.raises(GenerationError, match="at least two zones"):
        generate("aws", design(placement=placement), catalog)


@pytest.mark.parametrize("cloud", CLOUDS)
def test_each_connection_gives_only_the_access_it_needs(catalog: Catalog, cloud: str) -> None:
    text = generate(cloud, design(), catalog)["infra/envs/prod/addons.tf"]
    for grant in (
        "api.images.pull",
        "worker.images.pull",
        "api.clicks.write",
        "worker.clicks.read",
    ):
        assert f'"{grant}"' in text
    assert "api.clicks.read" not in text and "worker.clicks.write" not in text


def test_a_part_a_cloud_cannot_build_is_said_so(catalog: Catalog) -> None:
    files = build("azure", design(), catalog)
    assert "cannot create an Entra External ID tenant" in files["infra/README.md"]
    assert "people" not in files["infra/envs/prod/addons.tf"]


@pytest.mark.parametrize("cloud", ["aws", "azure"])
def test_prices_are_real_and_what_is_missing_is_named(catalog: Catalog, cloud: str) -> None:
    ir = design()
    region = getattr(catalog.regions["au_east"], cloud)
    book = load_book(catalog.root, cloud, region)
    assert book is not None
    parts = ("images", "clicks", "notes", "reports", "office", "files", "intake", "events")
    lines = [x for x in estimate(ir, catalog, book).lines if x.node_id in parts]
    assert {x.node_id for x in lines} == set(parts)
    assert lines and all(x.status == "priced" and x.source_url for x in lines)
    people = [x for x in estimate(ir, catalog, book).lines if x.node_id == "people"]
    assert [x.status for x in people] == ["priced" if cloud == "aws" else "price_unavailable"]


def test_a_missing_sla_figure_is_not_guessed(catalog: Catalog) -> None:
    figures = {
        cloud: {
            c.node_id: c.availability_pct
            for path in assess(design(), catalog, None, cloud).paths
            for c in path.components
        }
        for cloud in CLOUDS
    }
    assert str(figures["aws"]["people"]) == "99.9" and str(figures["gcp"]["people"]) == "99.95"
    assert str(figures["aws"]["notes"]) == "99.9" and figures["azure"]["notes"] is None
    assert str(figures["gcp"]["reports"]) == "99.99" and figures["gcp"]["notes"] is None
    assert figures["azure"]["people"] is None and figures["azure"]["clicks"] is None
    assert all("images" not in f for f in figures.values())  # pulled at start, not per request


def test_an_office_reaches_only_what_its_vpn_is_connected_to(catalog: Catalog) -> None:
    for cloud, reached in (
        ("aws", {"admin", "api"}),
        ("azure", {"admin", "api"}),
        ("gcp", {"admin"}),
    ):
        files = generate(cloud, design(), catalog)
        text = files["infra/envs/prod/addons.tf"]
        assert {t for t in ("admin", "api", "worker") if f'"office.{t}"' in text} == reached
        assert "sensitive   = true" in text  # the shared key
    assert "`office` to `api`" in files["infra/README.md"]  # Google Cloud: said, not skipped


@pytest.mark.parametrize("peer", ["203.0.113.10", "10.0.0.1", "vpn.example.com"])
def test_a_vpn_needs_a_real_device_address(catalog: Catalog, peer: str) -> None:
    ir = design()
    office = next(n for n in ir.nodes if n.id == "office")
    office.props["peer_ip"] = peer
    with pytest.raises(GenerationError, match="public address"):
        generate("azure", ir, catalog)


def test_an_office_range_may_not_overlap_the_network(catalog: Catalog) -> None:
    ir = design()
    next(n for n in ir.nodes if n.id == "office").props["remote_cidr"] = "10.0.4.0/24"
    with pytest.raises(GenerationError, match="overlaps"):
        generate("aws", ir, catalog)


def test_an_australian_design_calls_its_model_through_the_australian_profile(
    catalog: Catalog,
) -> None:
    text = generate("aws", design(), catalog)["infra/envs/prod/addons.tf"]
    assert '"au.anthropic.' in text and '"worker.summary.invoke"' in text


def test_a_crowded_data_flow_is_split_not_refused(catalog: Catalog) -> None:
    names = [d.file for d in diagrams(design(), catalog, "aws")]
    assert len(names) == len(set(names))
    assert {"dataflow-alb.json", "dataflow-alb-2.json"} <= set(names)


def test_every_addon_kind_has_a_place_in_the_module(catalog: Catalog) -> None:
    for kind, (variable, by_cloud) in _PROPS.items():
        for cloud, props in by_cloud.items():
            sizes = addon_size(catalog.root, kind, "small")
            worked_out = {"name", "model_id", "profile_id"}
            assert set(props) <= {*catalog.kinds[kind].props, *sizes, *worked_out}
            folder = catalog.root / "templates" / cloud / "modules" / "addons"
            declared = f'variable "{variable}"' in (folder / "variables.tf").read_text("utf-8")
            assert declared is bool(props), (cloud, kind)
