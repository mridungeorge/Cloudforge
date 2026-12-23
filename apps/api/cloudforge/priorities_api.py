"""Preview a priority ranking, then accept it as a new version."""

from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from cloudforge import priorities
from cloudforge.auth import EDITOR, VIEWER, charge
from cloudforge.catalog.loader import Catalog
from cloudforge.deps import CatalogDep
from cloudforge.engines_api import Outlook, outlook
from cloudforge.ir.models import ArchitectureIR, PriorityProfile
from cloudforge.ir.ops import OpError, OpList, apply_ops
from cloudforge.projects_store import StoreDep
from cloudforge.store import Conflict, NotFound, ProjectState

router = APIRouter(prefix="/v1/projects", tags=["priorities"])


def _distinct(ranking: list[str]) -> list[str]:
    if len(ranking) != len(set(ranking)):
        raise ValueError("each priority can be ranked once")
    return ranking


Ranking = Annotated[list[PriorityProfile], Field(max_length=3), AfterValidator(_distinct)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    priorities: Ranking


class PreviewRequest(_Request):
    cloud: Literal["aws", "azure", "gcp"] = "aws"


class ApplyRequest(_Request):
    base_version: int


class Figures(BaseModel):
    # None when this cloud has no prices or SLA data.
    monthly_usd: Decimal | None
    availability_pct: Decimal | None
    high: int
    findings: list[str]


class Preview(BaseModel):
    base_version: int
    changes: list[str]
    not_covered: list[str]
    before: Figures
    after: Figures
    blockers: list[str]


def _figures(seen: Outlook) -> Figures:
    return Figures(
        monthly_usd=seen.monthly_usd,
        availability_pct=seen.availability_pct,
        high=sum(f.severity == "high" for f in seen.findings),
        findings=[f"{f.severity}: {f.title}" for f in seen.findings],
    )


def _result(ir: ArchitectureIR, catalog: Catalog, ops: list[dict[str, object]]) -> ArchitectureIR:
    try:
        return apply_ops(ir, OpList.validate_python(ops), catalog)
    except OpError as error:
        raise HTTPException(
            422, detail={"issues": [i.model_dump() for i in error.issues]}
        ) from None


@router.post("/{project_id}/priorities/preview", dependencies=[*VIEWER, charge("engines", 2)])
def preview(project_id: str, body: PreviewRequest, store: StoreDep, catalog: CatalogDep) -> Preview:
    try:
        state = store.get(project_id)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    planned = priorities.plan(state.ir, catalog, list(body.priorities))
    ranking = list(body.priorities)
    before = outlook(state.ir, catalog, body.cloud)
    after = outlook(_result(state.ir, catalog, planned.ops), catalog, body.cloud)
    stops = priorities.blockers(after.findings, catalog, ranking)
    return Preview(
        base_version=state.version,
        changes=planned.changes,
        not_covered=planned.not_covered + ([after.unchecked] if after.unchecked else []),
        before=_figures(before),
        after=_figures(after),
        blockers=[f"{f.title}: {f.detail}" for f in stops],
    )


@router.post("/{project_id}/priorities/apply", dependencies=[*EDITOR, charge("edits")])
def accept(
    project_id: str, body: ApplyRequest, store: StoreDep, catalog: CatalogDep
) -> ProjectState:
    try:
        state = store.get(project_id)
        if state.version != body.base_version:
            raise Conflict("the design changed since the preview; preview it again")
        planned = priorities.plan(state.ir, catalog, list(body.priorities))
        if not planned.ops:
            return state
        return store.append(project_id, state.version, _result(state.ir, catalog, planned.ops))
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    except Conflict as error:
        raise HTTPException(409, str(error)) from error
