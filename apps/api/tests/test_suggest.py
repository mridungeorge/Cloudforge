"""Suggestions are measured on the design, always say what they give up, and can be applied."""

import json
from pathlib import Path
from typing import Any, get_args

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.services import load_needs
from cloudforge.engines_api import price_book
from cloudforge.generate.bundle import build
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.ops import OpList, apply_ops
from cloudforge.main import app
from cloudforge.review.engine import evaluate_design
from cloudforge.suggest import CHANGES, Suggestions, _conditions, load_advice, suggest
from fastapi.testclient import TestClient

GOLDEN = Path(__file__).parent / "golden"
CLOUDS = ("aws", "azure", "gcp")


def design(name: str = "three_tier", drop: tuple[str, ...] = ()) -> ArchitectureIR:
    raw: dict[str, Any] = json.loads((GOLDEN / f"{name}.json").read_text("utf-8"))
    raw["nodes"] = [n for n in raw["nodes"] if n["id"] not in drop]
    raw["edges"] = [e for e in raw["edges"] if not {e["from"], e["to"]} & set(drop)]
    return ArchitectureIR.model_validate(raw)


def bare() -> ArchitectureIR:
    """The internet straight to a load balancer, one tier of servers and a database."""
    ir = design(drop=("waf", "cdn", "dns", "cache"))
    raw = json.loads(ir.model_dump_json(by_alias=True))
    raw["edges"].append(
        {"from": "internet", "to": "alb", "protocol": "https", "port": 443, "exposure": "public"}
    )
    return ArchitectureIR.model_validate(raw)


def found(ir: ArchitectureIR, catalog: Catalog, cloud: str = "aws") -> Suggestions:
    return suggest(ir, catalog, price_book(ir, catalog, cloud), cloud)  # type: ignore[arg-type]


def test_the_advice_file_and_the_code_name_the_same_things(catalog: Catalog) -> None:
    advice = load_advice(catalog.root)
    assert set(advice.changes) == set(CHANGES)
    assert all(c.benefits and c.trade_offs for c in advice.changes.values())
    needs = {n.id for n in load_needs(catalog.root)}
    assert {i.need for i in advice.ideas} <= needs
    # Each condition is one the code can answer: a design with everything meets most of them.
    known = set.union(*(_conditions(design(n)) for n in
                        ("three_tier", "container_platform", "serverless_api")))  # fmt: skip
    assert {i.when for i in advice.ideas} <= known


@pytest.mark.parametrize("cloud", CLOUDS)
def test_figures_are_the_engines_own_and_the_change_can_be_applied(
    catalog: Catalog, cloud: str
) -> None:
    ir = bare()
    result = found(ir, catalog, cloud)
    titles = {s.id for s in result.suggestions if s.kind == "change"}
    assert titles == {"servers_to_containers-web", "add_cache-db", "add_cdn-alb", "add_waf-alb"}
    for s in result.suggestions:
        after = apply_ops(ir, OpList.validate_python(s.ops), catalog)
        cost, availability, review = evaluate_design(
            after, catalog, price_book(after, catalog, cloud), cloud  # type: ignore[arg-type]
        )  # fmt: skip
        assert s.after.monthly == (cost.totals.on_demand if cost else None)
        assert s.after.availability_pct == availability.composite_pct
        assert s.after.high == review.high
    assert result.now.monthly
    ir.placement.primary_region = "sg_central"  # a region with no price book: never a zero
    assert found(ir, catalog, cloud).now.monthly is None


@pytest.mark.parametrize("cloud", CLOUDS)
def test_every_suggested_change_still_exports(catalog: Catalog, cloud: str) -> None:
    ir = bare()
    for s in found(ir, catalog, cloud).suggestions:
        after = apply_ops(ir, OpList.validate_python(s.ops), catalog)
        assert build(cloud, after, catalog), s.id


def test_a_swap_keeps_the_place_name_and_connections(catalog: Catalog) -> None:
    ir = design()
    swap = next(s for s in found(ir, catalog).suggestions if s.id == "servers_to_containers-web")
    after = apply_ops(ir, OpList.validate_python(swap.ops), catalog)
    old, new = (next(n for n in d.nodes if n.id == "web") for d in (ir, after))
    assert (new.kind, new.name, new.parent) == ("container_service", old.name, old.parent)
    assert {(e.from_, e.to) for e in after.edges} == {(e.from_, e.to) for e in ir.edges}


def test_nothing_already_there_is_suggested(catalog: Catalog) -> None:
    ids = {s.id for s in found(design(), catalog).suggestions}
    assert not {i for i in ids if i.startswith(("add_cache", "add_cdn", "add_waf"))}


def test_an_idea_has_services_and_disappears_once_it_is_met(catalog: Catalog) -> None:
    ir = design()
    ideas = {i.need: i for i in found(ir, catalog).ideas}
    assert {"user_sign_in", "data_warehouse", "threat_detection"} <= set(ideas)
    assert ideas["user_sign_in"].services[0].name == "Amazon Cognito"
    assert all(i.services and i.benefit and i.trade_off for i in ideas.values())
    after = apply_ops(ir, OpList.validate_python(ideas["user_sign_in"].ops), catalog)
    assert "user_sign_in" not in {i.need for i in found(after, catalog, "azure").ideas}


def test_an_empty_design_gets_no_ideas_and_the_route_answers(catalog: Catalog) -> None:
    empty = design().model_copy(update={"nodes": [], "edges": []})
    assert found(empty, catalog).ideas == []
    body = json.loads(design().model_dump_json(by_alias=True))
    reply = TestClient(app).post("/v1/engines/suggestions?cloud=azure", json=body)
    assert reply.status_code == 200 and reply.json()["suggestions"]


def test_kinds_are_the_two_the_screen_shows() -> None:
    from cloudforge.suggest import Suggestion

    assert get_args(Suggestion.model_fields["kind"].annotation) == ("change", "fix")
