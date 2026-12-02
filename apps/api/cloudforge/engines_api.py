"""Cost, availability and review for a design. Every figure carries its source."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from cloudforge.availability.engine import Availability
from cloudforge.catalog.loader import Catalog
from cloudforge.deps import CatalogDep
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.validate import validate_graph
from cloudforge.pricing.engine import Estimate
from cloudforge.pricing.models import PriceBook, load_book
from cloudforge.review.engine import Review, evaluate_design

router = APIRouter(prefix="/v1/engines", tags=["engines"])


class Evaluation(BaseModel):
    cost: Estimate | None
    availability: Availability
    review: Review


def price_book(ir: ArchitectureIR, catalog: Catalog) -> PriceBook | None:
    region = catalog.regions[ir.placement.primary_region].aws
    return load_book(catalog.root, "aws", region)


@router.post("/evaluate", response_model=Evaluation)
def evaluate(ir: ArchitectureIR, catalog: CatalogDep) -> Evaluation:
    issues = validate_graph(ir, catalog)
    if issues:
        raise HTTPException(422, detail=[i.model_dump() for i in issues])
    cost, availability, review = evaluate_design(ir, catalog, price_book(ir, catalog))
    return Evaluation(cost=cost, availability=availability, review=review)
