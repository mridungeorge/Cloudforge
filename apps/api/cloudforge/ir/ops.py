"""The only ways to change a design. The canvas uses these now; the agent tools will too."""

from collections.abc import Sequence
from itertools import count
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import (
    ArchitectureIR,
    CheckId,
    Decision,
    Edge,
    ExtraEnvironment,
    Id,
    Node,
    Placement,
    Reason,
    Requirements,
    Suppression,
    Text,
)
from cloudforge.ir.validate import Issue, validate_graph


class OpError(Exception):
    def __init__(self, issues: list[Issue]) -> None:
        super().__init__("; ".join(i.message for i in issues))
        self.issues = issues


def _fail(code: str, message: str, node_id: str | None = None) -> OpError:
    return OpError([Issue(code=code, message=message, node_id=node_id)])


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class AddNode(_Op):
    op: Literal["add_node"]
    kind: Id
    name: Text
    parent: Id | None = None
    id: Id | None = None
    props: dict[str, Any] = Field(default_factory=dict)


class UpdateNode(_Op):
    """Only the fields sent are changed. A null prop or usage value removes the override."""

    op: Literal["update_node"]
    id: Id
    name: Text | None = None
    parent: Id | None = None
    props: dict[str, Any] = Field(default_factory=dict)
    usage: dict[str, Any] = Field(default_factory=dict)


class RemoveNode(_Op):
    op: Literal["remove_node"]
    id: Id


class Connect(_Op):
    op: Literal["connect"]
    from_: Id = Field(alias="from")
    to: Id
    protocol: Literal["https", "http", "tcp", "udp", "grpc"]
    port: Annotated[int, Field(ge=1, le=65535)]
    exposure: Literal["public", "private"] = "private"
    data_gb_month: Annotated[float, Field(ge=0)] | None = None


class Disconnect(_Op):
    op: Literal["disconnect"]
    from_: Id = Field(alias="from")
    to: Id


class SetRequirements(_Op):
    op: Literal["set_requirements"]
    patch: dict[str, Any]


class SetPlacement(_Op):
    op: Literal["set_placement"]
    patch: dict[str, Any]


class RecordDecision(_Op):
    op: Literal["record_decision"]
    topic: Text
    choice: Text
    why: Annotated[str, Field(min_length=1, max_length=2000)]
    alternatives: list[Text] = Field(default_factory=list)


class SuppressCheck(_Op):
    op: Literal["suppress_check"]
    check: CheckId
    reason: Reason


class UnsuppressCheck(_Op):
    op: Literal["unsuppress_check"]
    check: CheckId


class SetEnvironments(_Op):
    """Replace the environments built beside the design's own one."""

    op: Literal["set_environments"]
    environments: list[ExtraEnvironment] = Field(max_length=4)


class SetLandingZone(_Op):
    """Whether each environment gets its own account, subscription or project, with guardrails."""

    op: Literal["set_landing_zone"]
    enabled: bool


Op = Annotated[
    AddNode
    | UpdateNode
    | RemoveNode
    | Connect
    | Disconnect
    | SetRequirements
    | SetPlacement
    | RecordDecision
    | SuppressCheck
    | UnsuppressCheck
    | SetEnvironments
    | SetLandingZone,
    Field(discriminator="op"),
]
OpList: TypeAdapter[list[Op]] = TypeAdapter(list[Op])


def _free_id(prefix: str, taken: set[str], separator: str = "_") -> str:
    return next(c for n in count(1) if (c := f"{prefix}{separator}{n}") not in taken)


def _node(ir: ArchitectureIR, node_id: str) -> Node:
    for node in ir.nodes:
        if node.id == node_id:
            return node
    raise _fail("unknown_node", f"there is no node '{node_id}'", node_id)


def _merge(current: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in (current | patch).items() if v is not None}


def _apply(ir: ArchitectureIR, op: Op) -> None:
    match op:
        case AddNode():
            taken = {n.id for n in ir.nodes}
            node_id = op.id or _free_id(op.kind, taken)
            ir.nodes.append(
                Node(id=node_id, kind=op.kind, name=op.name, parent=op.parent, props=op.props)
            )
        case UpdateNode():
            node = _node(ir, op.id)
            if op.name is not None:
                node.name = op.name
            if "parent" in op.model_fields_set:
                node.parent = op.parent
            node.props = _merge(node.props, op.props)
            node.usage = _merge(node.usage, op.usage)
        case RemoveNode():
            _node(ir, op.id)
            gone = {op.id}
            while more := {n.id for n in ir.nodes if n.parent in gone} - gone:
                gone |= more
            ir.nodes = [n for n in ir.nodes if n.id not in gone]
            ir.edges = [e for e in ir.edges if e.from_ not in gone and e.to not in gone]
        case Connect():
            edge = Edge.model_validate(op.model_dump(exclude={"op"}, by_alias=False))
            ends = (op.from_, op.to)
            ir.edges = [e for e in ir.edges if (e.from_, e.to) != ends]
            ir.edges.append(edge)
        case Disconnect():
            kept = [e for e in ir.edges if (e.from_, e.to) != (op.from_, op.to)]
            if len(kept) == len(ir.edges):
                raise _fail("unknown_edge", f"no edge {op.from_} -> {op.to}", op.from_)
            ir.edges = kept
        case SetRequirements():
            ir.requirements = Requirements.model_validate(ir.requirements.model_dump() | op.patch)
        case SetPlacement():
            ir.placement = Placement.model_validate(ir.placement.model_dump() | op.patch)
        case RecordDecision():
            decision_id = _free_id("d", {d.id for d in ir.decisions}, separator="")
            ir.decisions.append(Decision(id=decision_id, **op.model_dump(exclude={"op"})))
        case SuppressCheck():
            ir.suppressions = [s for s in ir.suppressions if s.check != op.check]
            ir.suppressions.append(Suppression(check=op.check, reason=op.reason))
        case UnsuppressCheck():
            rest = [s for s in ir.suppressions if s.check != op.check]
            if len(rest) == len(ir.suppressions):
                raise _fail("unknown_suppression", f"{op.check} is not suppressed")
            ir.suppressions = rest
        case SetEnvironments():
            ir.environments = op.environments
        case SetLandingZone():
            ir.landing_zone = op.enabled


def apply_ops(ir: ArchitectureIR, ops: Sequence[Op], catalog: Catalog) -> ArchitectureIR:
    """Return a new IR, or raise OpError. All ops apply or none do.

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
    before = {(i.code, i.message) for i in validate_graph(ir, catalog)}
    new = [i for i in validate_graph(result, catalog) if (i.code, i.message) not in before]
    if new:
        raise OpError(new)
    # Re-validate the whole document so size limits hold.
    return ArchitectureIR.model_validate_json(result.model_dump_json())
