"""Deterministic converters from the CloudForge IR to Archify's JSON (brief section 14).

Field names follow Archify v3.3.4's schemas (packages/catalog/archify/schemas). One converter per
mode: an architecture diagram of the whole design, and a request sequence and a data flow for
each entry point. Layout is left to Archify ("auto"), so no coordinates are invented here.
"""

from collections import Counter
from dataclasses import dataclass
from typing import Any, Literal

from cloudforge.availability.engine import request_paths
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import INTERNET, ArchitectureIR, Edge, Node

Mode = Literal["architecture", "sequence", "dataflow"]
CONTAINERS = frozenset({"network", "subnet_tier"})
# Archify's component types, from the catalog group of each kind.
_TYPES = {
    "network": "cloud",
    "edge": "cloud",
    "compute": "backend",
    "data": "database",
    "messaging": "messagebus",
    "security": "security",
    "operations": "cloud",
    "other": "cloud",
}
_FRONTEND = frozenset({"static_site"})
_COLUMNS: tuple[tuple[str, frozenset[str]], ...] = (
    ("Edge", frozenset({"edge", "network"})),
    ("Compute", frozenset({"compute"})),
    ("Messaging and security", frozenset({"messaging", "security", "operations", "other"})),
    ("Data", frozenset({"data"})),
)
_STEP = 28  # vertical gap between sequence messages
_ROWS = 5  # Archify's data flow rows per stage
_MAX_TRIALS = 2000  # row placements tried before a data flow is reported as not fitting
# Archify measures sublabels at about 3.6 px a character at its smallest legible size; labels are
# larger. These widths keep every name readable without shortening it.
_SUB_PX = 4.0
_LABEL_PX = 6.5


def _needed(label: str, sublabel: str) -> int:
    return int(max(_SUB_PX * len(sublabel), _LABEL_PX * len(label))) + 24


_MAX_MESSAGES = 40


@dataclass(frozen=True)
class Diagram:
    mode: Mode
    file: str  # the JSON file name; the HTML has the same stem
    title: str
    document: dict[str, Any]


def _type(node: Node, catalog: Catalog) -> str:
    if node.kind in _FRONTEND:
        return "frontend"
    return _TYPES[catalog.kinds[node.kind].group]


def _service(node: Node, catalog: Catalog, cloud: str) -> str:
    return catalog.service_name(node.kind, node.props, cloud)


def _meta(ir: ArchitectureIR, title: str, file: str) -> dict[str, Any]:
    return {
        "title": title,
        "subtitle": f"{ir.project.name} ({ir.project.environment})",
        "output": file.replace(".json", ".html"),
        "feedback_links": False,  # a client-facing document
        "quality_profile": "standard",
    }


def _internet() -> dict[str, Any]:
    return {"id": INTERNET, "type": "external", "label": "Internet", "sublabel": "users"}


def _edge_label(edge: Edge) -> str:
    return f"{edge.protocol.upper()} :{edge.port}"


def architecture(ir: ArchitectureIR, catalog: Catalog, cloud: str) -> dict[str, Any]:
    file = "architecture.json"
    nodes = {n.id: n for n in ir.nodes}
    shown = [n for n in ir.nodes if n.kind not in CONTAINERS]
    components: list[dict[str, Any]] = []
    if any(e.from_ == INTERNET for e in ir.edges):
        components.append(_internet())
    for node in shown:
        components.append(
            {
                "id": node.id,
                "type": _type(node, catalog),
                "label": node.name,
                "sublabel": _service(node, catalog, cloud),
                "explanation": catalog.kinds[node.kind].title,
            }
        )
    region = catalog.regions[ir.placement.primary_region]
    boundaries: list[dict[str, Any]] = [
        {
            "kind": "region",
            "label": f"Region {getattr(region, cloud)} ({region.title}), "
            f"{ir.placement.zones} zones",
            "wraps": [n.id for n in shown],
        }
    ]
    for tier in (n for n in ir.nodes if n.kind == "subnet_tier"):
        inside = [n.id for n in shown if n.parent == tier.id]
        if inside:
            boundaries.append({"kind": "security-group", "label": tier.name, "wraps": inside})
    connections = []
    for edge in ir.edges:
        if edge.from_ != INTERNET and nodes[edge.from_].kind in CONTAINERS:
            continue
        connections.append(
            {
                "id": f"{edge.from_}-to-{edge.to}",
                "from": edge.from_,
                "to": edge.to,
                "label": _edge_label(edge),
                "variant": "emphasis" if edge.exposure == "public" else "default",
            }
        )
    title = f"{ir.project.name}: architecture on {cloud.upper()}"
    return {
        "schema_version": 1,
        "diagram_type": "architecture",
        "meta": _meta(ir, title, file),
        "layout": {"mode": "auto"},
        "components": components,
        "boundaries": boundaries,
        "connections": connections,
    }


def _entries(ir: ArchitectureIR) -> dict[str, list[list[str]]]:
    """Request paths grouped by the first component a request reaches after DNS."""
    nodes = {n.id: n for n in ir.nodes}
    grouped: dict[str, list[list[str]]] = {}
    for path in request_paths(ir):
        entry = next((p for p in path if nodes[p].kind != "dns_zone"), path[0])
        grouped.setdefault(entry, []).append(path)
    return grouped


def _edge(ir: ArchitectureIR, a: str, b: str) -> Edge | None:
    return next((e for e in ir.edges if e.from_ == a and e.to == b), None)


def sequence(
    ir: ArchitectureIR, catalog: Catalog, cloud: str, entry: str, paths: list[list[str]]
) -> dict[str, Any]:
    nodes = {n.id: n for n in ir.nodes}
    file = f"sequence-{entry}.json"
    order: list[str] = []
    for path in paths:
        order += [p for p in path if p not in order]
    participants = [_internet()] + [
        {
            "id": n,
            "type": _type(nodes[n], catalog),
            "label": nodes[n].name,
            "sublabel": _service(nodes[n], catalog, cloud),
        }
        for n in order
    ]
    messages: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def say(a: str, b: str, label: str, variant: str) -> None:
        y = 170 + _STEP * len(messages)
        messages.append({"id": f"m{len(messages) + 1}", "from": a, "to": b, "y": y,
                         "label": label, "variant": variant})  # fmt: skip

    # The paths share prefixes: walk them as a tree, so each call is answered before the caller
    # answers its own caller, and the request ends back at the user.
    tree: dict[str, list[str]] = {}
    for path in paths:
        caller = INTERNET
        for hop in path:
            if nodes[hop].kind == "dns_zone":
                if (INTERNET, hop) not in seen:
                    seen.add((INTERNET, hop))
                    say(INTERNET, hop, "resolve name", "default")
                    say(hop, INTERNET, "address", "return")
                continue
            if hop not in tree.setdefault(caller, []):
                tree[caller].append(hop)
            caller = hop

    def visit(caller: str, trail: tuple[str, ...]) -> None:
        for hop in tree.get(caller, []):
            if hop in trail or len(messages) >= _MAX_MESSAGES:
                continue
            edge = _edge(ir, caller, hop)
            label = _edge_label(edge) if edge else "request"
            say(caller, hop, label, "emphasis" if caller == INTERNET else "default")
            visit(hop, (*trail, hop))
            say(hop, caller, "response", "return")

    visit(INTERNET, (INTERNET,))
    height = max(480, 170 + _STEP * len(messages) + 80)
    meta = _meta(ir, f"Request sequence from {nodes[entry].name}", file)
    # A participant box is about three quarters of its column.
    column = max(150, max(_needed(p["label"], p["sublabel"]) for p in participants) * 4 // 3)
    meta |= {"viewBox": [max(960, column * len(participants)), height], "column_fit": "spread"}
    return {
        "schema_version": 1,
        "diagram_type": "sequence",
        "meta": meta,
        "participants": participants,
        "messages": messages,
    }


class LayoutError(ValueError):
    """The design does not fit one of Archify's fixed layouts; the blueprint reports it."""


def _rows(order: list[str], stage: dict[str, int], pairs: list[tuple[str, str]]) -> dict[str, int]:
    """Rows for a data flow, so that no line crosses a node it does not connect.

    Archify's data flow has five rows per stage. A line leaves its source along the source's
    row and turns just before the target's stage, so the slots it passes on the source's row
    must be empty, and a line within one stage must not jump over a node in that stage.
    """

    def blocked(a: str, b: str, rows: dict[str, int]) -> set[tuple[int, int]]:
        sa, sb = stage[a], stage[b]
        if sa == sb:
            low, high = sorted((rows[a], rows[b]))
            return {(sa, r) for r in range(low + 1, high)}
        step = 1 if sb > sa else -1
        return {(s, rows[a]) for s in range(sa + step, sb, step)}

    def fits(rows: dict[str, int]) -> bool:
        taken = {(stage[n], r) for n, r in rows.items()}
        if len(taken) < len(rows):
            return False
        return not any(
            cell in taken
            for a, b in pairs
            if a in rows and b in rows
            for cell in blocked(a, b, rows)
        )

    too_many = "too many components on one entry point's path for a data flow diagram"
    trials = 0

    def place(i: int, rows: dict[str, int]) -> dict[str, int] | None:
        nonlocal trials
        if i == len(order):
            return rows
        node = order[i]
        # Prefer the row of whatever feeds this node, so lines stay straight.
        feeders = [rows[a] for a, b in pairs if b == node and a in rows]
        for row in dict.fromkeys([*feeders, *range(_ROWS)]):
            trials += 1
            if trials > _MAX_TRIALS:  # the search is exponential; stop instead of hanging
                raise LayoutError(too_many)
            trial = rows | {node: row}
            if fits(trial) and (found := place(i + 1, trial)):
                return found
        return None

    if any(count > _ROWS for count in Counter(stage[n] for n in order).values()):
        raise LayoutError(too_many)
    found = place(0, {})
    if found is None:
        raise LayoutError(too_many)
    return found


def dataflow(
    ir: ArchitectureIR, catalog: Catalog, cloud: str, entry: str, paths: list[list[str]]
) -> dict[str, Any]:
    nodes = {n.id: n for n in ir.nodes}
    file = f"dataflow-{entry}.json"
    # Archify allows five stages, so columns follow the kind of component, not the hop count.
    on_path: list[str] = []
    for path in paths:
        on_path += [p for p in path if nodes[p].kind != "dns_zone" and p not in on_path]
    columns: list[list[str]] = [[] for _ in _COLUMNS]
    for member in on_path:
        group = catalog.kinds[nodes[member].kind].group
        columns[next(i for i, (_, gs) in enumerate(_COLUMNS) if group in gs)].append(member)
    used = [i for i, members in enumerate(columns) if members]
    depth = {INTERNET: 0} | {m: used.index(i) + 1 for i in used for m in columns[i]}
    labels = ["Internet"] + [_COLUMNS[i][0] for i in used]
    pairs: list[tuple[str, str]] = []
    for path in paths:
        hops = [INTERNET] + [p for p in path if nodes[p].kind != "dns_zone"]
        pairs += [pair for pair in zip(hops, hops[1:], strict=False) if pair not in pairs]
    rows = _rows([INTERNET, *on_path], depth, pairs)
    flow_nodes = [_internet() | {"stage": 0, "row": rows[INTERNET]}]
    for member in on_path:
        node = nodes[member]
        flow_nodes.append(
            {
                "id": member,
                "type": _type(node, catalog),
                "label": node.name,
                "sublabel": _service(node, catalog, cloud),
                "stage": depth[member],
                "row": rows[member],
            }
        )
    classification = ir.requirements.data_classification or "unclassified"
    flows: list[dict[str, Any]] = []
    for a, b in pairs:
        edge = _edge(ir, a, b)
        forward = depth[b] > depth[a]
        flows.append(
            {
                "id": f"{a}-to-{b}",
                "from": a,
                "to": b,
                "label": _edge_label(edge) if edge else "request",
                "classification": classification if a != INTERNET else "public",
                "variant": "emphasis" if a == INTERNET else "default" if forward else "dashed",
            }
        )
    meta = _meta(ir, f"Data flow from {nodes[entry].name}", file)
    # Archify's showcase profile sizes nodes and places labels itself when no geometry is given.
    meta["quality_profile"] = "showcase"
    return {
        "schema_version": 1,
        "diagram_type": "dataflow",
        "meta": meta,
        "stages": [{"label": label} for label in labels],
        "nodes": flow_nodes,
        "flows": flows,
    }


def diagrams(ir: ArchitectureIR, catalog: Catalog, cloud: str) -> list[Diagram]:
    """Every blueprint diagram for one cloud, in a stable order."""
    found = [Diagram("architecture", "architecture.json", "Architecture",
                     architecture(ir, catalog, cloud))]  # fmt: skip
    names = {n.id: n.name for n in ir.nodes}
    for entry, paths in _entries(ir).items():
        for mode, convert in (("sequence", sequence), ("dataflow", dataflow)):
            document = convert(ir, catalog, cloud, entry, paths)
            title = f"{'Request sequence' if mode == 'sequence' else 'Data flow'}: {names[entry]}"
            found.append(Diagram(mode, f"{mode}-{entry}.json", title, document))  # type: ignore[arg-type]
    return found
