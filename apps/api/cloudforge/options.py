"""The same design taken in different directions, side by side (Decision 253).

Each option is the design with one priority profile put first, as ``priorities.plan`` does it, and
measured by the engines. "Simplest to run" also makes the suggested moves off servers. An option
that would change nothing is said to be the design already.
"""

from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from cloudforge import priorities
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.ops import OpError, OpList, apply_ops
from cloudforge.pricing.models import PriceBook
from cloudforge.suggest import CHANGES, Figures, measure

Ops = list[dict[str, Any]]


class Option(BaseModel):
    id: str
    title: str
    aim: str
    changes: list[str]
    not_covered: list[str]
    figures: Figures
    ops: Ops


class Options(BaseModel):
    currency: str | None
    budget: Decimal | None
    availability_target_pct: float | None
    now: Figures
    options: list[Option]


_OPTIONS = (
    ("cost_first", "Lowest cost"),
    ("availability_first", "Stays up through failures"),
    ("simplicity_first", "Simplest to run"),
)


def _profile_ops(ir: ArchitectureIR, catalog: Catalog, profile: str) -> tuple[Ops, list[str]]:
    planned = priorities.plan(ir, catalog, [profile])
    return planned.ops, planned.changes


def _off_servers(ir: ArchitectureIR, catalog: Catalog) -> tuple[Ops, list[str]]:
    """Every server and cluster as serverless containers, where the design accepts it."""
    ops: Ops = []
    changes: list[str] = []
    for name in ("servers_to_containers", "cluster_to_containers"):
        for node, move in CHANGES[name](ir, catalog):
            try:
                apply_ops(ir, OpList.validate_python(ops + move), catalog)
            except OpError:
                continue
            ops += move
            changes.append(f"{node.name}: runs as serverless containers")
    return ops, changes


def compare(ir: ArchitectureIR, catalog: Catalog, book: PriceBook | None, cloud: str) -> Options:
    now, currency, _ = measure(ir, catalog, book, cloud)
    profiles = priorities.load_profiles(catalog)
    options = []
    for profile_id, title in _OPTIONS:
        profile = profiles[profile_id]
        ops, changes = _profile_ops(ir, catalog, profile_id)
        not_covered = list(profile.not_covered)
        if profile_id == "simplicity_first":
            moves, moved = _off_servers(ir, catalog)
            ops, changes = ops + moves, changes + moved
            not_covered = [] if moved else not_covered
        try:
            design = apply_ops(ir, OpList.validate_python(ops), catalog)
        except OpError:  # a design this direction cannot be applied to has no such option
            continue
        options.append(
            Option(
                id=profile_id,
                title=title,
                aim=profile.optimises_for,
                changes=changes,
                not_covered=not_covered,
                figures=measure(design, catalog, book, cloud)[0],
                ops=ops,
            )
        )
    return Options(
        currency=currency,
        budget=ir.requirements.budget_monthly_usd,
        availability_target_pct=ir.requirements.availability_target_pct,
        now=now,
        options=options,
    )
