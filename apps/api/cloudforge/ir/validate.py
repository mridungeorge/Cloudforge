"""Graph rules and catalog constraints (brief section 4)."""

from collections import Counter

from pydantic import BaseModel, ValidationError

from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.models import PROVIDER_SERVICE
from cloudforge.ir.models import INTERNET, ArchitectureIR, Node

# Administration ports that no public edge may reach (brief section 5 hard rules).
ADMIN_PORTS = {22: "SSH", 3389: "RDP", 5985: "WinRM", 5986: "WinRM over TLS"}


class Issue(BaseModel):
    code: str
    message: str
    node_id: str | None = None


def validate_graph(ir: ArchitectureIR, catalog: Catalog) -> list[Issue]:
    """Return every problem found; an empty list means the graph is valid."""
    nodes = {n.id: n for n in ir.nodes}
    return [
        *_ids(ir),
        *_regions(ir, catalog),
        *_environments(ir),
        *(issue for n in ir.nodes for issue in _node(n, nodes, catalog)),
        *_edges(ir, nodes, catalog),
    ]


def _ids(ir: ArchitectureIR) -> list[Issue]:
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
    for n in ir.nodes:
        if n.id == INTERNET:
            issues.append(
                Issue(code="reserved_id", message=f"'{INTERNET}' is reserved", node_id=n.id)
            )
    return issues


def _regions(ir: ArchitectureIR, catalog: Catalog) -> list[Issue]:
    return [
        Issue(code="unknown_region", message=f"unknown region '{region}'")
        for region in (ir.placement.primary_region, ir.placement.dr_region)
        if region is not None and region not in catalog.regions
    ]


def _environments(ir: ArchitectureIR) -> list[Issue]:
    names = [ir.project.environment, *(e.id for e in ir.environments)]
    return [
        Issue(code="duplicate_environment", message=f"environment '{name}' is repeated")
        for name, count in Counter(names).items()
        if count > 1
    ]


def _in_cycle(start: Node, nodes: dict[str, Node]) -> bool:
    seen: set[str] = set()
    current = start.parent
    while current is not None and current in nodes and current not in seen:
        if current == start.id:
            return True
        seen.add(current)
        current = nodes[current].parent
    return False


def _node(node: Node, nodes: dict[str, Node], catalog: Catalog) -> list[Issue]:
    issues: list[Issue] = []

    def add(code: str, message: str) -> None:
        issues.append(Issue(code=code, message=f"{node.id}: {message}", node_id=node.id))

    entry = catalog.kinds.get(node.kind)
    if entry is None:
        add("unknown_kind", f"kind '{node.kind}' is not in the catalog")

    parent = nodes.get(node.parent) if node.parent else None
    if node.parent and parent is None:
        add("unknown_parent", f"parent '{node.parent}' does not exist")
    elif _in_cycle(node, nodes):
        add("containment_cycle", "containment loops back to itself")
    elif entry is not None:
        if parent is None and not entry.allow_root:
            add("parent_not_allowed", f"{node.kind} must sit inside {entry.allowed_parents}")
        elif parent is not None and parent.kind not in entry.allowed_parents:
            add("parent_not_allowed", f"{node.kind} cannot sit inside {parent.kind}")

    if entry is not None:
        for code, resolve, values in (
            ("invalid_prop", catalog.resolve_props, node.props),
            ("invalid_usage", catalog.resolve_usage, node.usage),
        ):
            try:
                resolve(node.kind, values)
            except ValidationError as error:
                for detail in error.errors():
                    where = ".".join(str(p) for p in detail["loc"])
                    add(code, f"{where}: {detail['msg']}" if where else detail["msg"])
    if node.kind == PROVIDER_SERVICE:
        for cloud, listed in catalog.services.items():
            chosen = node.props.get(cloud)
            if chosen and chosen not in {s.id for s in listed.services}:
                add("unknown_service", f"'{chosen}' is not in the {cloud} service list")
    return issues


def _edges(ir: ArchitectureIR, nodes: dict[str, Node], catalog: Catalog) -> list[Issue]:
    issues: list[Issue] = []
    for edge in ir.edges:
        label = f"{edge.from_} -> {edge.to}"
        source, target = nodes.get(edge.from_), nodes.get(edge.to)

        def add(code: str, message: str, node_id: str, label: str = label) -> None:
            issues.append(Issue(code=code, message=f"{label}: {message}", node_id=node_id))

        from_internet = edge.from_ == INTERNET
        if target is None or (source is None and not from_internet):
            add("dangling_edge", "an end of this edge does not exist", edge.from_)
            continue
        if edge.from_ == edge.to:
            add("self_edge", "a node cannot connect to itself", edge.to)
            continue

        target_entry = catalog.kinds.get(target.kind)
        if from_internet and edge.exposure != "public":
            add("internet_edge_not_public", "edges from the internet are public", edge.to)
        # An edge from the internet is public whatever it claims to be.
        public = from_internet or edge.exposure == "public"
        if target_entry and public and not target_entry.accepts_public:
            add("public_edge_to_private_kind", f"{target.kind} is private only", edge.to)
        if public and edge.port in ADMIN_PORTS:
            add(
                "public_admin_port",
                f"port {edge.port} ({ADMIN_PORTS[edge.port]}) is never open to the internet; "
                "use the cloud's session service (SSM Session Manager, Azure Bastion, IAP)",
                edge.to,
            )
        if source is None:
            continue
        source_entry = catalog.kinds.get(source.kind)
        if source_entry and target_entry and target.kind not in source_entry.connects_to:
            add("connection_not_allowed", f"{source.kind} cannot call {target.kind}", edge.from_)
    return issues
