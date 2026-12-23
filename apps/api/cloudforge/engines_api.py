"""Cost, availability and review for a design. Every figure carries its source."""

from decimal import Decimal
from typing import Literal, get_args

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from cloudforge import ratelimit
from cloudforge.auth import CurrentUser
from cloudforge.availability.engine import Availability
from cloudforge.catalog.loader import Catalog
from cloudforge.deps import CatalogDep
from cloudforge.environments import environment_design
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.validate import validate_graph
from cloudforge.options import Options
from cloudforge.options import compare as compare_options
from cloudforge.pricing.engine import Estimate
from cloudforge.pricing.models import PriceBook, load_book
from cloudforge.review.engine import Finding, Review, evaluate_design
from cloudforge.suggest import Suggestions, suggest

router = APIRouter(prefix="/v1/engines", tags=["engines"])


class Evaluation(BaseModel):
    cost: Estimate | None
    availability: Availability
    review: Review


# The clouds the engines answer for. Prices are kept for some regions only.
Cloud = Literal["aws", "azure", "gcp"]
CLOUDS: tuple[Cloud, ...] = get_args(Cloud)
NO_PRICES = "There is no price book for this region."


class Comparison(BaseModel):
    clouds: dict[str, Evaluation]
    # Why a cloud's column has no cost figures.
    unavailable: dict[str, str]


def price_book(ir: ArchitectureIR, catalog: Catalog, cloud: Cloud = "aws") -> PriceBook | None:
    region = getattr(catalog.regions[ir.placement.primary_region], cloud)
    return load_book(catalog.root, cloud, region)


def _check(ir: ArchitectureIR, catalog: Catalog) -> None:
    issues = validate_graph(ir, catalog)
    if issues:
        raise HTTPException(422, detail=[i.model_dump() for i in issues])


def _evaluate(ir: ArchitectureIR, catalog: Catalog, cloud: Cloud) -> Evaluation:
    book = price_book(ir, catalog, cloud)
    cost, availability, review = evaluate_design(ir, catalog, book, cloud)
    return Evaluation(cost=cost, availability=availability, review=review)


# Findings that need prices or SLA figures, so they mean nothing for a cloud without them.
_NEEDS_DATA = {"AV10", "AV11", "CS01", "CS03", "CS04"}


class Outlook(BaseModel):
    # Figures are None for a cloud with no prices or SLA data.
    monthly_usd: Decimal | None
    availability_pct: Decimal | None
    findings: list[Finding]
    unchecked: str | None


def outlook(ir: ArchitectureIR, catalog: Catalog, cloud: str) -> Outlook:
    """A review for any cloud with Terraform, including one without figures yet."""
    if cloud in CLOUDS:
        found = _evaluate(ir, catalog, cloud)
        return Outlook(
            monthly_usd=found.cost.totals.on_demand if found.cost else None,
            availability_pct=found.availability.composite_pct,
            findings=found.review.findings,
            unchecked=None if found.cost else f"Cost is not checked: {NO_PRICES}",
        )
    review = evaluate_design(ir, catalog, None, "aws")[2]  # design rules only
    return Outlook(
        monthly_usd=None,
        availability_pct=None,
        findings=[f for f in review.findings if f.rule_id not in _NEEDS_DATA],
        unchecked="Cost and availability are not checked for this cloud: it has no data yet.",
    )


@router.post("/evaluate", response_model=Evaluation)
def evaluate(
    ir: ArchitectureIR, catalog: CatalogDep, user: CurrentUser, cloud: Cloud = "aws"
) -> Evaluation:
    ratelimit.check("engines", user.id)
    _check(ir, catalog)
    return _evaluate(ir, catalog, cloud)


class EnvironmentFigures(BaseModel):
    id: str
    size: str
    currency: str | None
    monthly: Decimal | None
    complete: bool
    availability_pct: Decimal | None


def environment_figures(
    ir: ArchitectureIR, catalog: Catalog, cloud: Cloud
) -> list[EnvironmentFigures]:
    """What each environment costs a month and promises, the design's own first."""
    designs = [(ir.project.environment, "design", ir)]
    designs += [(e.id, e.size, environment_design(ir, e, catalog)) for e in ir.environments]
    rows = []
    for name, size, design in designs:
        found = _evaluate(design, catalog, cloud)
        rows.append(
            EnvironmentFigures(
                id=name,
                size=size,
                currency=found.cost.currency if found.cost else None,
                monthly=found.cost.totals.on_demand if found.cost else None,
                complete=bool(found.cost and found.cost.complete),
                availability_pct=found.availability.composite_pct,
            )
        )
    return rows


@router.post("/suggestions", response_model=Suggestions)
def suggestions(
    ir: ArchitectureIR, catalog: CatalogDep, user: CurrentUser, cloud: Cloud = "aws"
) -> Suggestions:
    """What to change or add, each measured on a copy of the design."""
    ratelimit.check("engines", user.id, ratelimit.HEAVY)
    _check(ir, catalog)
    return suggest(ir, catalog, price_book(ir, catalog, cloud), cloud)


@router.post("/options", response_model=Options)
def options(
    ir: ArchitectureIR, catalog: CatalogDep, user: CurrentUser, cloud: Cloud = "aws"
) -> Options:
    """The design taken in different directions, each measured."""
    ratelimit.check("engines", user.id, ratelimit.HEAVY)
    _check(ir, catalog)
    return compare_options(ir, catalog, price_book(ir, catalog, cloud), cloud)


@router.post("/environments", response_model=list[EnvironmentFigures])
def environments(
    ir: ArchitectureIR, catalog: CatalogDep, user: CurrentUser, cloud: Cloud = "aws"
) -> list[EnvironmentFigures]:
    ratelimit.check("engines", user.id, ratelimit.HEAVY)
    _check(ir, catalog)
    return environment_figures(ir, catalog, cloud)


@router.post("/compare", response_model=Comparison)
def compare(ir: ArchitectureIR, catalog: CatalogDep, user: CurrentUser) -> Comparison:
    """The same design on every cloud that has data, for the side-by-side view (FR-07)."""
    ratelimit.check("engines", user.id)
    _check(ir, catalog)
    clouds = {cloud: _evaluate(ir, catalog, cloud) for cloud in CLOUDS}
    return Comparison(
        clouds={**clouds},
        unavailable={cloud: NO_PRICES for cloud, found in clouds.items() if found.cost is None},
    )
