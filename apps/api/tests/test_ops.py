"""IR edit operations shared by the canvas and (later) the agent. Covers FR-05, FR-06."""

from typing import Any

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.ops import OpError, OpList, apply_ops

Doc = dict[str, Any]


def apply(doc: Doc, catalog: Catalog, *ops: Doc) -> ArchitectureIR:
    return apply_ops(ArchitectureIR.model_validate(doc), OpList.validate_python(list(ops)), catalog)


def test_add_node_generates_a_free_id(three_tier: Doc, catalog: Catalog) -> None:
    add = {"op": "add_node", "kind": "vm_group", "name": "Worker", "parent": "app_subnets"}
    ir = apply(three_tier, catalog, add, add)
    assert [n.id for n in ir.nodes][-2:] == ["vm_group_1", "vm_group_2"]


def test_original_is_untouched(three_tier: Doc, catalog: Catalog) -> None:
    ir = ArchitectureIR.model_validate(three_tier)
    before = ir.model_dump_json()
    apply_ops(ir, OpList.validate_python([{"op": "remove_node", "id": "web"}]), catalog)
    assert ir.model_dump_json() == before


def test_remove_takes_descendants_and_edges(three_tier: Doc, catalog: Catalog) -> None:
    ir = apply(three_tier, catalog, {"op": "remove_node", "id": "app_subnets"})
    assert {"app_subnets", "web"}.isdisjoint(n.id for n in ir.nodes)
    assert [(e.from_, e.to) for e in ir.edges] == [("internet", "alb")]


def test_update_merges_props_and_none_removes(three_tier: Doc, catalog: Catalog) -> None:
    ir = apply(
        three_tier,
        catalog,
        {
            "op": "update_node",
            "id": "web",
            "name": "Front",
            "props": {"vcpu": 4, "memory_gb": None},
        },
    )
    web = next(n for n in ir.nodes if n.id == "web")
    assert web.name == "Front"
    assert web.props == {"vcpu": 4, "min_instances": 2, "max_instances": 6}


def test_connect_replaces_and_disconnect_removes(three_tier: Doc, catalog: Catalog) -> None:
    ir = apply(
        three_tier,
        catalog,
        {"op": "connect", "from": "web", "to": "db", "protocol": "tcp", "port": 3306},
    )
    assert [e.port for e in ir.edges if e.from_ == "web"] == [3306]
    ir = apply(three_tier, catalog, {"op": "disconnect", "from": "web", "to": "db"})
    assert len(ir.edges) == 2


@pytest.mark.parametrize(
    ("op", "code"),
    [
        (
            {"op": "connect", "from": "db", "to": "web", "protocol": "tcp", "port": 1},
            "connection_not_allowed",
        ),
        (
            {
                "op": "connect",
                "from": "internet",
                "to": "db",
                "protocol": "tcp",
                "port": 1,
                "exposure": "public",
            },
            "public_edge_to_private_kind",
        ),
        ({"op": "add_node", "kind": "vm_group", "name": "X"}, "parent_not_allowed"),
        ({"op": "add_node", "kind": "mainframe", "name": "X"}, "unknown_kind"),
        ({"op": "update_node", "id": "web", "props": {"vcpu": 0}}, "invalid_prop"),
        ({"op": "update_node", "id": "net", "parent": "app_subnets"}, "containment_cycle"),
        ({"op": "update_node", "id": "ghost", "name": "X"}, "unknown_node"),
        ({"op": "remove_node", "id": "ghost"}, "unknown_node"),
        ({"op": "disconnect", "from": "db", "to": "web"}, "unknown_edge"),
        ({"op": "set_placement", "patch": {"primary_region": "moon_1"}}, "unknown_region"),
        ({"op": "set_requirements", "patch": {"nonsense": 1}}, "invalid_patch"),
    ],
)
def test_refused_with_a_reason(three_tier: Doc, catalog: Catalog, op: Doc, code: str) -> None:
    with pytest.raises(OpError) as caught:
        apply(three_tier, catalog, op)
    assert code in {i.code for i in caught.value.issues}
    assert all(i.message for i in caught.value.issues)


def test_existing_problems_do_not_block_unrelated_edits(three_tier: Doc, catalog: Catalog) -> None:
    three_tier["nodes"][5]["props"]["vcpu"] = 0
    ir = apply(three_tier, catalog, {"op": "update_node", "id": "db", "name": "Orders"})
    assert ir.nodes[-1].name == "Orders"


def test_requirements_and_decisions(three_tier: Doc, catalog: Catalog) -> None:
    ir = apply(
        three_tier,
        catalog,
        {"op": "set_requirements", "patch": {"rpo_minutes": 15}},
        {"op": "set_placement", "patch": {"zones": 2}},
        {"op": "record_decision", "topic": "zones", "choice": "2", "why": "cost"},
    )
    assert ir.requirements.rpo_minutes == 15
    assert ir.requirements.availability_target_pct == 99.95
    assert ir.placement.zones == 2
    assert ir.decisions[-1].id == "d2"
