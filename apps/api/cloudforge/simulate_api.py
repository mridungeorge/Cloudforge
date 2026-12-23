"""Route for the simulate panel (FR-12)."""

from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from cloudforge.auth import charge
from cloudforge.deps import CatalogDep
from cloudforge.engines_api import _check
from cloudforge.ir.models import ArchitectureIR
from cloudforge.simulate import Simulation, simulate

router = APIRouter(prefix="/v1/engines", tags=["engines"])


class SimulateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ir: ArchitectureIR
    failed_nodes: list[str] = Field(default_factory=list, max_length=200)
    failed_zone: bool = False
    load_factor: Decimal = Field(default=Decimal(1), ge=Decimal("0.01"), le=Decimal(1000))


@router.post("/simulate", response_model=Simulation, dependencies=[charge("engines")])
def simulate_design(
    body: SimulateRequest, catalog: CatalogDep, cloud: Literal["aws", "azure", "gcp"] = "aws"
) -> Simulation:
    """Path trace, failure drill and load slider, from the engines only."""
    _check(body.ir, catalog)
    try:
        return simulate(
            body.ir, catalog, cloud, body.failed_nodes, body.failed_zone, body.load_factor
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
