"""Cost, budgets, availability and review for an AI design, per hosting lens (AFR-05..09)."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from cloudforge import ratelimit
from cloudforge.ai.catalog import AiCatalog
from cloudforge.ai.deps import AiCatalogDep
from cloudforge.ai.graph import Design
from cloudforge.ai.lenses import load_lens
from cloudforge.ai.models import LENSES, AiIR, Lens
from cloudforge.ai.review import AiEvaluation, evaluate
from cloudforge.ai.validate import validate_ai
from cloudforge.auth import CurrentUser

router = APIRouter(prefix="/v1/ai/engines", tags=["ai engines"])


class AiComparison(BaseModel):
    lenses: dict[str, AiEvaluation]


def checked(ir: AiIR, catalog: AiCatalog) -> Design:
    issues = validate_ai(ir, catalog)
    if issues:
        raise HTTPException(422, detail=[i.model_dump() for i in issues])
    return Design(ir, catalog)


@router.post("/evaluate")
def evaluate_design(
    ir: AiIR, catalog: AiCatalogDep, user: CurrentUser, lens: Lens = "direct"
) -> AiEvaluation:
    ratelimit.check("engines", user.id)
    return evaluate(checked(ir, catalog), load_lens(catalog, lens))


@router.post("/compare")
def compare(ir: AiIR, catalog: AiCatalogDep, user: CurrentUser) -> AiComparison:
    """The same design under each hosting lens. A missing figure stays missing in its column."""
    ratelimit.check("engines", user.id)
    design = checked(ir, catalog)
    return AiComparison(
        lenses={lens: evaluate(design, load_lens(catalog, lens)) for lens in LENSES}
    )
