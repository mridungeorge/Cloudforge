"""Graph rules (brief section 4 and validation step 1 of section 12)."""

from collections.abc import Callable
from typing import Any

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.validate import validate_graph

from .conftest import read_fixture

Doc = dict[str, Any]


def codes(doc: Doc, catalog: Catalog) -> set[str]:
    return {i.code for i in validate_graph(ArchitectureIR.model_validate(doc), catalog)}


def node(doc: Doc, node_id: str) -> Doc:
    found: Doc = next(n for n in doc["nodes"] if n["id"] == node_id)
    return found


def edge(src: str, dst: str, exposure: str = "private") -> Doc:
    return {
        "from": src,
        "to": dst,
        "protocol": "tcp",
        "port": 443,
        "exposure": exposure,
    }


def test_three_tier_is_valid(three_tier: Doc, catalog: Catalog) -> None:
    assert codes(three_tier, catalog) == set()


def test_brief_example_is_a_fragment(catalog: Catalog) -> None:
    # Shape-valid, but it names nodes it does not define.
    assert codes(read_fixture("brief_example.json"), catalog) == {
        "unknown_parent",
        "dangling_edge",
    }


CASES: list[tuple[str, Callable[[Doc], object]]] = [
    ("unknown_kind", lambda d: node(d, "web").update(kind="mainframe")),
    ("duplicate_id", lambda d: d["nodes"].append(dict(node(d, "web")))),
    ("duplicate_id", lambda d: d["decisions"].append(dict(d["decisions"][0]))),
    ("reserved_id", lambda d: node(d, "net").update(id="internet")),
    ("unknown_parent", lambda d: node(d, "web").update(parent="nowhere")),
    ("containment_cycle", lambda d: node(d, "net").update(parent="app_subnets")),
    ("parent_not_allowed", lambda d: node(d, "web").update(parent="net")),
    ("parent_not_allowed", lambda d: node(d, "web").update(parent=None)),
    ("dangling_edge", lambda d: d["edges"].append(edge("web", "ghost"))),
    ("dangling_edge", lambda d: d["edges"].append(edge("web", "internet"))),
    ("self_edge", lambda d: d["edges"].append(edge("web", "web"))),
    ("connection_not_allowed", lambda d: d["edges"].append(edge("db", "web"))),
    (
        "public_edge_to_private_kind",
        lambda d: d["edges"].append(edge("web", "db", "public")),
    ),
    (
        "public_edge_to_private_kind",
        lambda d: d["edges"].append(edge("internet", "db", "public")),
    ),
    ("internet_edge_not_public", lambda d: d["edges"][0].update(exposure="private")),
    ("public_admin_port", lambda d: d["edges"][0].update(port=22)),
    ("public_admin_port", lambda d: d["edges"][0].update(port=3389)),
    ("invalid_prop", lambda d: node(d, "web")["props"].update(colour="red")),
    ("invalid_prop", lambda d: node(d, "web")["props"].update(vcpu=0)),
    ("invalid_prop", lambda d: node(d, "web")["props"].update(vcpu="2")),
    ("invalid_prop", lambda d: node(d, "db")["props"].update(engine="oracle")),
    ("invalid_prop", lambda d: node(d, "web")["props"].update(min_instances=9)),
    ("invalid_prop", lambda d: node(d, "net").update(props={"cidr": "not-a-cidr"})),
    ("invalid_usage", lambda d: node(d, "web")["usage"].update(hours_per_month=9000)),
    ("unknown_region", lambda d: d["placement"].update(primary_region="moon_1")),
    ("unknown_region", lambda d: d["placement"].update(dr_region="moon_1")),
]


@pytest.mark.parametrize(("code", "mutate"), CASES)
def test_rule(
    three_tier: Doc, catalog: Catalog, code: str, mutate: Callable[[Doc], object]
) -> None:
    mutate(three_tier)
    assert code in codes(three_tier, catalog)


def test_issue_names_the_node(three_tier: Doc, catalog: Catalog) -> None:
    node(three_tier, "web")["props"]["vcpu"] = 0
    (issue,) = validate_graph(ArchitectureIR.model_validate(three_tier), catalog)
    assert issue.node_id == "web"
    assert "vcpu" in issue.message
