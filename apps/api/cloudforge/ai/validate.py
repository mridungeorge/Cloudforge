"""Graph rules and catalog constraints for AI designs (AI brief section 4).

Only what makes a document meaningless is refused here. A design that is merely incomplete,
such as a retriever not yet joined to an index, stays editable and is reported by the review.
"""

from collections import Counter

from pydantic import ValidationError

from cloudforge.ai.catalog import AiCatalog
from cloudforge.ai.models import USER, AiIR, AiNode
from cloudforge.ir.models import _small_map
from cloudforge.ir.validate import Issue


def validate_ai(ir: AiIR, catalog: AiCatalog) -> list[Issue]:
    """Return every problem found; an empty list means the graph is valid."""
    nodes = {n.id: n for n in ir.nodes}
    return [
        *_ids(ir),
        *_regions(ir, catalog),
        *(issue for n in ir.nodes for issue in _node(n, catalog)),
        *_edges(ir, nodes, catalog),
    ]


def _ids(ir: AiIR) -> list[Issue]:
    issues = []
    for label, ids in (
        ("node", [n.id for n in ir.nodes]),
        ("decision", [d.id for d in ir.decisions]),
    ):
        for item, count in Counter(ids).items():
            if count > 1:
                issues.append(
                    Issue(code="duplicate_id", message=f"{label} id '{item}' is repeated")
                )
    issues += [
        Issue(code="reserved_id", message=f"'{USER}' is reserved", node_id=n.id)
        for n in ir.nodes
        if n.id == USER
    ]
    return issues


def _regions(ir: AiIR, catalog: AiCatalog) -> list[Issue]:
    return [
        Issue(code="unknown_region", message=f"unknown region '{region}'")
        for region in (ir.placement.primary_region, ir.placement.fallback_region)
        if region is not None and region not in catalog.regions
    ]


def _node(node: AiNode, catalog: AiCatalog) -> list[Issue]:
    if node.kind not in catalog.kinds:
        message = f"{node.id}: kind '{node.kind}' is not in the AI catalog"
        return [Issue(code="unknown_kind", message=message, node_id=node.id)]
    issues: list[Issue] = []
    for lens, values in node.overrides:  # free-form maps, so only their size is checked
        try:
            _small_map(values)
        except ValueError as error:
            message = f"{node.id}: overrides.{lens}: {error}"
            issues.append(Issue(code="invalid_overrides", message=message, node_id=node.id))
    for code, resolve, values in (
        ("invalid_prop", catalog.resolve_props, node.props),
        ("invalid_usage", catalog.resolve_usage, node.usage),
    ):
        try:
            resolve(node.kind, values)
        except ValidationError as error:
            for detail in error.errors():
                where = ".".join(str(p) for p in detail["loc"])
                message = f"{where}: {detail['msg']}" if where else detail["msg"]
                issues.append(Issue(code=code, message=f"{node.id}: {message}", node_id=node.id))
    return issues


def _edges(ir: AiIR, nodes: dict[str, AiNode], catalog: AiCatalog) -> list[Issue]:
    issues: list[Issue] = []
    seen: set[tuple[str, str]] = set()
    for edge in ir.edges:
        label = f"{edge.from_} -> {edge.to}"

        def add(code: str, message: str, node_id: str, label: str = label) -> None:
            issues.append(Issue(code=code, message=f"{label}: {message}", node_id=node_id))

        source, target = nodes.get(edge.from_), nodes.get(edge.to)
        from_user = edge.from_ == USER
        if target is None or (source is None and not from_user):
            add("dangling_edge", "an end of this edge does not exist", edge.from_)
            continue
        if edge.from_ == edge.to:
            add("self_edge", "a node cannot connect to itself", edge.to)
            continue
        if (edge.from_, edge.to) in seen:
            add("duplicate_edge", "these two are already connected", edge.from_)
        seen.add((edge.from_, edge.to))

        target_entry = catalog.kinds.get(target.kind)
        if from_user:
            if target_entry and not target_entry.accepts_user:
                add("user_edge_not_allowed", f"people cannot call a {target.kind} directly",
                    edge.to)  # fmt: skip
            if edge.carries not in ("request", "audio"):
                add("user_edge_carries", "a caller sends a request or audio", edge.to)
            continue
        assert source is not None
        source_entry = catalog.kinds.get(source.kind)
        if source_entry and target_entry and target.kind not in source_entry.connects_to:
            add("connection_not_allowed", f"{source.kind} cannot call {target.kind}", edge.from_)
        both_models = source.kind == "chat_model" and target.kind == "chat_model"
        if (edge.carries == "fallback") != both_models:
            add(
                "fallback_edge",
                "a fallback edge joins a chat model to the model that backs it up, "
                "and nothing else joins two chat models",
                edge.from_,
            )
    return issues
