"""AI reference patterns: design fragments turned into ordinary operations (AFR-09)."""

from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from cloudforge.agent.patterns import PatternError
from cloudforge.ai.catalog import AiCatalog
from cloudforge.ai.models import USER, AiIR
from cloudforge.ai.ops import AiAddNode, AiConnect, AiOp
from cloudforge.ir.ops import RecordDecision

# One of these per design is enough, so a second pattern reuses the first one's.
SHARED = {"tracing", "eval_suite", "ai_gateway"}


class AiPatternNode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    kind: str
    name: str
    props: dict[str, Any] = Field(default_factory=dict)
    usage: dict[str, Any] = Field(default_factory=dict)


class Reference(BaseModel):
    """A product or project whose shape informed a pattern. Linked and credited, never copied."""

    model_config = ConfigDict(extra="forbid")
    title: str
    url: str
    licence: str
    read: str


class AiPattern(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    title: str
    summary: str
    use_when: str
    avoid_when: str
    # The curriculum lesson the pattern follows (an id from curriculum.yaml).
    lesson: str
    reference: Reference | None = None
    open_decision: str | None = None
    nodes: list[AiPatternNode]
    edges: list[dict[str, Any]]


@lru_cache
def load_ai_patterns(root: Path) -> Mapping[str, AiPattern]:
    found = {}
    for path in sorted((root / "patterns").glob("*.yaml"), key=lambda p: p.parts):
        pattern = AiPattern.model_validate(yaml.safe_load(path.read_text("utf-8")))
        if pattern.id != path.stem:
            raise ValueError(f"{path.name}: file name does not match id '{pattern.id}'")
        found[pattern.id] = pattern
    return found


def ai_pattern_ops(
    ir: AiIR, catalog: AiCatalog, pattern_id: str, params: Mapping[str, Any] | None = None
) -> list[AiOp]:
    """``params`` override props as ``node_id.prop``, using the pattern's own node ids."""
    patterns = load_ai_patterns(catalog.root)
    if pattern_id not in patterns:
        raise PatternError(f"unknown pattern '{pattern_id}'; choose from {sorted(patterns)}")
    pattern = patterns[pattern_id]
    overrides: dict[str, dict[str, Any]] = {}
    known = {n.id for n in pattern.nodes}
    for key, value in (params or {}).items():
        node_id, _, prop = key.partition(".")
        if node_id not in known or not prop:
            raise PatternError(
                f"param '{key}' must be node_id.prop with one of the nodes "
                f"{', '.join(sorted(known))}. Region and zones go in ir_set_placement; "
                "leave params empty to use the pattern as it is"
            )
        overrides.setdefault(node_id, {})[prop] = value

    ops: list[AiOp] = []
    ids: dict[str, str] = {USER: USER}
    taken = {n.id for n in ir.nodes}
    for wanted in pattern.nodes:
        shared = next((n for n in ir.nodes if n.kind == wanted.kind in SHARED), None)
        if shared is not None:
            ids[wanted.id] = shared.id
            continue
        node_id, n = wanted.id, 2
        while node_id in taken:
            node_id, n = f"{wanted.id}_{n}", n + 1
        taken.add(node_id)
        ids[wanted.id] = node_id
        ops.append(
            AiAddNode(
                op="add_node",
                id=node_id,
                kind=wanted.kind,
                name=wanted.name,
                props=wanted.props | overrides.get(wanted.id, {}),
                usage=wanted.usage,
            )
        )
    present = {(e.from_, e.to) for e in ir.edges}
    for edge in pattern.edges:
        ends = (ids[edge["from"]], ids[edge["to"]])
        if ends not in present:
            ops.append(
                AiConnect.model_validate(edge | {"op": "connect", "from": ends[0], "to": ends[1]})
            )
    if pattern.open_decision:
        ops.append(
            RecordDecision(
                op="record_decision", topic=pattern.title, choice="open", why=pattern.open_decision
            )
        )
    return ops
