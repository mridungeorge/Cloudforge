"""Reference patterns: IR fragments turned into ordinary operations."""

from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import INTERNET, ArchitectureIR, Node
from cloudforge.ir.ops import AddNode, Connect, Op, RecordDecision
from cloudforge.ir.validate import Issue

# One of these per design is enough, so a second pattern reuses the first one's.
SHARED = {"network", "nat_egress", "firewall_rules", "observability", "backup_policy", "dns_zone"}


class PatternNode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    kind: str
    name: str
    parent: str | None = None
    props: dict[str, Any] = Field(default_factory=dict)


class Pattern(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    title: str
    summary: str
    use_when: str
    avoid_when: str
    open_decision: str | None = None
    nodes: list[PatternNode]
    edges: list[dict[str, Any]]


class PatternError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.issues = [Issue(code="pattern", message=message)]


@lru_cache
def load_patterns(catalog_root: Path) -> Mapping[str, Pattern]:
    found = {}
    for path in sorted((catalog_root / "patterns").glob("*.yaml"), key=lambda p: p.parts):
        pattern = Pattern.model_validate(yaml.safe_load(path.read_text("utf-8")))
        if pattern.id != path.stem:
            raise ValueError(f"{path.name}: file name does not match id '{pattern.id}'")
        found[pattern.id] = pattern
    return found


def _reusable(ir: ArchitectureIR, wanted: PatternNode, parent: str | None) -> Node | None:
    for node in ir.nodes:
        if node.kind != wanted.kind:
            continue
        if wanted.kind in SHARED:
            return node
        if wanted.kind == "subnet_tier":
            tier = wanted.props.get("tier", "private")
            if node.parent == parent and node.props.get("tier", "private") == tier:
                return node
    return None


def pattern_ops(
    ir: ArchitectureIR, catalog: Catalog, pattern_id: str, params: Mapping[str, Any]
) -> list[Op]:
    """``params`` override props as ``node_id.prop``, using the pattern's own node ids."""
    patterns = load_patterns(catalog.root)
    if pattern_id not in patterns:
        raise PatternError(f"unknown pattern '{pattern_id}'; choose from {sorted(patterns)}")
    pattern = patterns[pattern_id]
    overrides: dict[str, dict[str, Any]] = {}
    known = {n.id for n in pattern.nodes}
    for key, value in params.items():
        node_id, _, prop = key.partition(".")
        if node_id not in known or not prop:
            raise PatternError(
                f"param '{key}' must be node_id.prop with one of the nodes "
                f"{', '.join(sorted(known))}. Region and zones go in ir_set_placement; "
                "leave params empty to use the pattern as it is"
            )
        overrides.setdefault(node_id, {})[prop] = value

    ops: list[Op] = []
    ids: dict[str, str] = {INTERNET: INTERNET}
    taken = {n.id for n in ir.nodes}
    for wanted in pattern.nodes:
        parent = ids[wanted.parent] if wanted.parent else None
        existing = _reusable(ir, wanted, parent)
        if existing is not None:
            ids[wanted.id] = existing.id
            continue
        node_id, n = wanted.id, 2
        while node_id in taken:
            node_id, n = f"{wanted.id}_{n}", n + 1
        taken.add(node_id)
        ids[wanted.id] = node_id
        ops.append(
            AddNode(
                op="add_node",
                id=node_id,
                kind=wanted.kind,
                name=wanted.name,
                parent=parent,
                props=wanted.props | overrides.get(wanted.id, {}),
            )
        )
    present = {(e.from_, e.to) for e in ir.edges}
    for edge in pattern.edges:
        ends = (ids[edge["from"]], ids[edge["to"]])
        if ends not in present:
            ops.append(
                Connect.model_validate(edge | {"op": "connect", "from": ends[0], "to": ends[1]})
            )
    if pattern.open_decision:
        ops.append(
            RecordDecision(
                op="record_decision",
                topic=pattern.title,
                choice="open",
                why=pattern.open_decision,
            )
        )
    return ops
