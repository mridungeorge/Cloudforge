"""Composite availability per entry point, from published SLA rows only.

A contractual floor for the managed services on the path, not a forecast. A managed part with
no published figure makes the result unknown, never 100%. Your own code is not counted here:
its availability comes from the cloud design that hosts it.
"""

from decimal import ROUND_DOWN, ROUND_UP, Decimal

from pydantic import BaseModel

from cloudforge.ai.graph import Design
from cloudforge.ai.lenses import LensData, SlaRow
from cloudforge.ai.models import AiNode

MINUTES_PER_MONTH = Decimal(43_800)


class Component(BaseModel):
    node_id: str
    name: str
    service: str
    pct: Decimal | None
    source_url: str | None
    note: str | None = None


class PathAvailability(BaseModel):
    entry: str
    components: list[Component]
    not_counted: list[str]
    composite_pct: Decimal | None
    downtime_minutes_month: Decimal | None
    weakest: str | None
    unknown: list[str]
    target_pct: float | None
    meets_target: bool | None


class AiAvailability(BaseModel):
    lens: str
    paths: list[PathAvailability]
    composite_pct: Decimal | None
    """The lowest path, or None when any path is unknown or nothing managed is on a path."""
    note: str = (
        "An SLA is a service-credit threshold for the managed services on the path. Real "
        "availability also depends on your own code, its hosting, deployments and operations."
    )


def _row_pct(design: Design, node: AiNode, row: SlaRow | None) -> tuple[Decimal | None, str | None]:
    if row is None:
        return None, "no published SLA was found for this service"
    if row.pct is None:
        return None, row.note or "the provider publishes no figure for this"
    replicas = design.props(node.id).get("replicas")
    if row.min_replicas and replicas is not None and replicas < row.min_replicas:
        return None, f"the SLA needs {row.min_replicas} or more replicas; this has {replicas}"
    return row.pct, row.note


def _component(design: Design, node: AiNode, lens: LensData) -> Component | None:
    service = lens.service(node.kind)
    if service is None or not service.service:
        return None
    row = lens.sla.rows.get(node.kind)
    pct, note = _row_pct(design, node, row)
    backup = design.fallback_of(node.id)
    if pct is not None and backup is not None:
        other, _ = _row_pct(design, backup, lens.sla.rows.get(backup.kind))
        if other is not None and design.props(backup.id)["independent_endpoint"]:
            pct = (1 - (1 - pct / 100) * (1 - other / 100)) * 100
            note = f"with {backup.name} as an independent fallback"
    return Component(
        node_id=node.id,
        name=node.name,
        service=service.service,
        pct=pct,
        source_url=row.source_url if row else service.docs_url,
        note=note,
    )


def assess(design: Design, lens: LensData) -> AiAvailability:
    target = design.ir.requirements.availability_target_pct
    paths = []
    for entry in design.entries():
        components, not_counted = [], []
        for node in design.reachable(entry.id):
            if not design.catalog.kinds[node.kind].on_request_path or design.is_fallback(node.id):
                continue
            found = _component(design, node, lens)
            if found is None:
                not_counted.append(node.name)
            else:
                components.append(found)
        unknown = [c.name for c in components if c.pct is None]
        composite: Decimal | None = None
        if components and not unknown:
            composite = Decimal(100)
            for component in components:
                assert component.pct is not None
                composite = composite * component.pct / 100
            # Rounded down, like the cloud engine: a promise is never shown higher than it is.
            composite = composite.quantize(Decimal("0.0001"), ROUND_DOWN)
        known = [c for c in components if c.pct is not None]
        paths.append(
            PathAvailability(
                entry=entry.id,
                components=components,
                not_counted=not_counted,
                composite_pct=composite,
                downtime_minutes_month=None
                if composite is None
                else ((100 - composite) / 100 * MINUTES_PER_MONTH).quantize(
                    Decimal("0.1"), ROUND_UP
                ),
                weakest=min(known, key=lambda c: c.pct or Decimal(0)).name if known else None,
                unknown=unknown,
                target_pct=target,
                meets_target=None
                if composite is None or target is None
                else composite >= Decimal(str(target)),
            )
        )
    figures = [p.composite_pct for p in paths]
    overall = min(f for f in figures if f is not None) if figures and all(figures) else None
    return AiAvailability(lens=lens.info.lens, paths=paths, composite_pct=overall)
