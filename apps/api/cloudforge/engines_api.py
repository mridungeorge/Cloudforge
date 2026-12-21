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
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.validate import validate_graph
from cloudforge.pricing.engine import Estimate
from cloudforge.pricing.models import PriceBook, load_book
from cloudforge.review.engine import Finding, Review, evaluate_design

router = APIRouter(prefix="/v1/engines", tags=["engines"])


class Evaluation(BaseModel):
    cost: Estimate | None
    availability: Availability
    review: Review


# The clouds the engines answer for. Every one has SLA figures; NO_PRICES says which have no
# price book yet and why, so no view or answer leaves a silent gap.
Cloud = Literal["aws", "azure", "gcp"]
CLOUDS: tuple[Cloud, ...] = get_args(Cloud)
NO_PRICES: dict[str, str] = {"gcp": "Google Cloud prices need a Cloud Billing API key."}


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
        reason = NO_PRICES.get(cloud, "There is no price book for this region.")
        return Outlook(
            monthly_usd=found.cost.totals.on_demand if found.cost else None,
            availability_pct=found.availability.composite_pct,
            findings=found.review.findings,
            unchecked=None if found.cost else f"Cost is not checked: {reason}",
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


@router.post("/compare", response_model=Comparison)
def compare(ir: ArchitectureIR, catalog: CatalogDep, user: CurrentUser) -> Comparison:
    """The same design on every cloud that has data, for the side-by-side view (FR-07)."""
    ratelimit.check("engines", user.id)
    _check(ir, catalog)
    return Comparison(
        clouds={cloud: _evaluate(ir, catalog, cloud) for cloud in CLOUDS},
        unavailable=dict(NO_PRICES),
    )
