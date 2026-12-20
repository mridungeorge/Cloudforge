"""The only ways to change an AI design. The canvas and the agent tools both use these."""

from collections.abc import Sequence
from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter, ValidationError

from cloudforge.ai.catalog import AiCatalog
from cloudforge.ai.models import (
    AiEdge,
    AiIR,
    AiNode,
    AiPlacement,
    AiRequirements,
    Carries,
    Latency,
)
from cloudforge.ai.validate import validate_ai
from cloudforge.ir.models import Count, Decision, Id, Text
from cloudforge.ir.ops import (
    Disconnect,
    OpError,
    RecordDecision,
    RemoveNode,
    SetPlacement,
    SetRequirements,
    _fail,
    _free_id,
    _merge,
    _Op,
)
from cloudforge.ir.validate import Issue


class AiAddNode(_Op):
    op: Literal["add_node"]
    kind: Id
    name: Text
    id: Id | None = None
    props: dict[str, Any] = Field(default_factory=dict)
    usage: dict[str, Any] = Field(default_factory=dict)


class AiUpdateNode(_Op):
    """Only the fields sent are changed. A null prop or usage value removes the override."""

    op: Literal["update_node"]
    id: Id
    name: Text | None = None
    props: dict[str, Any] = Field(default_factory=dict)
    usage: dict[str, Any] = Field(default_factory=dict)
    latency: Latency | None = None
    """Sent as null, it removes the stated figure."""


class AiConnect(_Op):
    op: Literal["connect"]
    from_: Id = Field(alias="from")
    to: Id
    carries: Carries = "request"
    tokens_per_request: Count | None = None


AiOp = Annotated[
    AiAddNode
    | AiUpdateNode
    | RemoveNode
    | AiConnect
    | Disconnect
    | SetRequirements
    | SetPlacement
    | RecordDecision,
    Field(discriminator="op"),
]
AiOpList: TypeAdapter[list[AiOp]] = TypeAdapter(list[AiOp])


def _node(ir: AiIR, node_id: str) -> AiNode:
    for node in ir.nodes:
        if node.id == node_id:
            return node
    raise _fail("unknown_node", f"there is no node '{node_id}'", node_id)


def _apply(ir: AiIR, op: AiOp) -> None:
    match op:
        case AiAddNode():
            node_id = op.id or _free_id(op.kind, {n.id for n in ir.nodes})
            ir.nodes.append(
                AiNode(id=node_id, kind=op.kind, name=op.name, props=op.props, usage=op.usage)
            )
        case AiUpdateNode():
            node = _node(ir, op.id)
            if op.name is not None:
                node.name = op.name
            node.props = _merge(node.props, op.props)
            node.usage = _merge(node.usage, op.usage)
            if "latency" in op.model_fields_set:
                node.latency = op.latency
        case RemoveNode():
            _node(ir, op.id)
            ir.nodes = [n for n in ir.nodes if n.id != op.id]
            ir.edges = [e for e in ir.edges if op.id not in (e.from_, e.to)]
        case AiConnect():
            ends = (op.from_, op.to)
            ir.edges = [e for e in ir.edges if (e.from_, e.to) != ends]
            ir.edges.append(AiEdge.model_validate(op.model_dump(exclude={"op"}, by_alias=False)))
        case Disconnect():
            kept = [e for e in ir.edges if (e.from_, e.to) != (op.from_, op.to)]
            if len(kept) == len(ir.edges):
                raise _fail("unknown_edge", f"no edge {op.from_} -> {op.to}", op.from_)
            ir.edges = kept
        case SetRequirements():
            ir.requirements = AiRequirements.model_validate(ir.requirements.model_dump() | op.patch)
        case SetPlacement():
            ir.placement = AiPlacement.model_validate(ir.placement.model_dump() | op.patch)
        case RecordDecision():
            decision_id = _free_id("d", {d.id for d in ir.decisions}, separator="")
            ir.decisions.append(Decision(id=decision_id, **op.model_dump(exclude={"op"})))


def apply_ai_ops(ir: AiIR, ops: Sequence[AiOp], catalog: AiCatalog) -> AiIR:
    """Return a new design, or raise OpError. All ops apply or none do.

    Only problems the ops introduce are refused, so an already imperfect design stays editable.
    """
    result = ir.model_copy(deep=True)
    for op in ops:
        try:
            _apply(result, op)
        except ValidationError as error:
            raise OpError(
                [
                    Issue(
                        code="invalid_patch",
                        message=f"{'.'.join(map(str, d['loc']))}: {d['msg']}",
                    )
                    for d in error.errors()
                ]
            ) from error
    before = {(i.code, i.message) for i in validate_ai(ir, catalog)}
    new = [i for i in validate_ai(result, catalog) if (i.code, i.message) not in before]
    if new:
        raise OpError(new)
    return AiIR.model_validate_json(result.model_dump_json())
