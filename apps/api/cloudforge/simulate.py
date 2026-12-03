"""The simulate panel (brief section 7, FR-12): how the design behaves, without deploying it.

- Path trace: each request path from its entry point, with every hop's published SLA.
- Failure drill: mark nodes, or one zone, as failed and see which paths survive.
- Load slider: scale the design's traffic and see instance counts and the monthly cost move.

Everything comes from the availability and pricing engines; nothing here is estimated by a model.
"""

from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from cloudforge.availability.engine import assess
from cloudforge.catalog.loader import Catalog
from cloudforge.engines_api import price_book
from cloudforge.ir.models import ArchitectureIR
from cloudforge.pricing.derive import CLAMPED, SCALED
from cloudforge.pricing.engine import estimate

# Components that live in one zone unless the design spreads them. A zone failure in a design
# with one zone takes all of these down; managed regional services such as queues, functions,
# object storage and DNS keep running.
ZONAL = {
    "vm_single",
    "vm_group",
    "container_service",
    "kubernetes",
    "sql_database",
    "cache",
    "nat_egress",
    "load_balancer_http",
}
MAX_FACTOR = Decimal(1000)


class Hop(BaseModel):
    node_id: str
    kind: str
    availability_pct: Decimal | None
    configuration: str
    source_url: str | None
    failed: bool
    note: str | None = None


class TracedPath(BaseModel):
    entry: str
    hops: list[Hop]
    composite_pct: Decimal | None
    survives: bool


class Scaling(BaseModel):
    node_id: str
    kind: str
    instances: Decimal
    min_instances: int
    max_instances: int
    at_max: bool


class Simulation(BaseModel):
    cloud: str
    failed: list[str]
    failure_reasons: dict[str, str]
    paths: list[TracedPath]
    load_factor: Decimal
    scaling: list[Scaling]
    monthly_usd: Decimal | None
    baseline_monthly_usd: Decimal | None
    notes: list[str]


def _failures(
    ir: ArchitectureIR, catalog: Catalog, cloud: str, nodes: list[str], zone: bool
) -> dict[str, str]:
    known = {n.id for n in ir.nodes}
    if unknown := [n for n in nodes if n not in known]:
        raise ValueError(f"no such node: {', '.join(unknown)}")
    reasons = {n: "marked as failed" for n in nodes}
    if zone:
        if ir.placement.zones < 2:
            for node in ir.nodes:
                if node.kind in ZONAL:
                    reasons.setdefault(node.id, "the design runs in one zone")
        else:
            spof = assess(ir, catalog, None, cloud).single_points_of_failure
            for item in spof:
                if item["node_id"]:
                    reasons.setdefault(item["node_id"], f"lost with the zone: {item['reason']}")
    return reasons


def _scaled(ir: ArchitectureIR, catalog: Catalog, factor: Decimal) -> ArchitectureIR:
    scaled = ir.model_copy(deep=True)
    for node in scaled.nodes:
        usage = catalog.resolve_usage(node.kind, node.usage)
        limits = catalog.usage_models[node.kind].model_fields
        changed: dict[str, Any] = dict(node.usage)
        for key, value in usage.items():
            if key in SCALED and isinstance(value, int | float) and not isinstance(value, bool):
                changed[key] = float(Decimal(str(value)) * factor)
                for rule in limits[key].metadata:  # stay inside the catalog's own bounds
                    if (most := getattr(rule, "le", None)) is not None:
                        changed[key] = min(changed[key], float(most))
        if node.kind in CLAMPED:  # the engine clamps to the node's own maximum as well
            average, _, high = CLAMPED[node.kind]
            props = catalog.resolve_props(node.kind, node.props)
            changed[average] = min(changed.get(average, usage[average]), float(props[high]))
        node.usage = changed
    return scaled


def _scaling(ir: ArchitectureIR, catalog: Catalog, factor: Decimal) -> list[Scaling]:
    out = []
    for node in ir.nodes:
        if node.kind not in CLAMPED:
            continue
        average, low, high = CLAMPED[node.kind]
        props = catalog.resolve_props(node.kind, node.props)
        usage = catalog.resolve_usage(node.kind, node.usage)
        wanted = Decimal(str(usage[average])) * factor
        instances = min(max(wanted, Decimal(props[low])), Decimal(props[high]))
        out.append(
            Scaling(
                node_id=node.id,
                kind=node.kind,
                instances=instances.quantize(Decimal("0.1")),
                min_instances=int(props[low]),
                max_instances=int(props[high]),
                at_max=wanted >= Decimal(props[high]),
            )
        )
    return out


def simulate(
    ir: ArchitectureIR,
    catalog: Catalog,
    cloud: str = "aws",
    failed_nodes: list[str] | None = None,
    failed_zone: bool = False,
    load_factor: Decimal = Decimal(1),
) -> Simulation:
    if not Decimal("0.01") <= load_factor <= MAX_FACTOR:
        raise ValueError(f"the load factor must be between 0.01 and {MAX_FACTOR}")
    reasons = _failures(ir, catalog, cloud, list(failed_nodes or []), failed_zone)
    book = price_book(ir, catalog, cloud) if cloud in ("aws", "azure") else None  # type: ignore[arg-type]
    found = assess(ir, catalog, book, cloud)
    paths = []
    for path in found.paths:
        hops = [
            Hop(
                node_id=c.node_id,
                kind=c.kind,
                availability_pct=c.availability_pct,
                configuration=c.configuration,
                source_url=c.source_url,
                failed=c.node_id in reasons,
                note=None if c.availability_pct is not None else "no published SLA",
            )
            for c in path.components
        ]
        if not hops:
            continue
        paths.append(
            TracedPath(
                entry=hops[0].node_id,
                hops=hops,
                composite_pct=path.composite_pct,
                survives=not any(h.failed for h in hops),
            )
        )
    notes = [
        "A drill shows whether a path has a component left to serve it; recovery time and data "
        "loss come from the recovery checks, and the local lab runs the drill for real."
    ]
    monthly = baseline = None
    if book is not None:
        baseline = estimate(ir, catalog, book, with_range=False).totals.on_demand
        monthly = (
            baseline
            if load_factor == 1
            else estimate(
                _scaled(ir, catalog, load_factor), catalog, book, with_range=False
            ).totals.on_demand
        )
    else:
        notes.append("This cloud has no prices yet, so cost does not move.")
    return Simulation(
        cloud=cloud,
        failed=sorted(reasons),
        failure_reasons=reasons,
        paths=paths,
        load_factor=load_factor,
        scaling=_scaling(ir, catalog, load_factor),
        monthly_usd=monthly,
        baseline_monthly_usd=baseline,
        notes=notes,
    )
