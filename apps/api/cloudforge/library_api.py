"""Browse the principles library, preview an entry on a design, and apply it in one click."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from cloudforge import priorities
from cloudforge.auth import EDITOR, VIEWER, charge, current_user
from cloudforge.catalog.loader import Catalog
from cloudforge.deps import CatalogDep
from cloudforge.engines_api import outlook
from cloudforge.library import Entry, load_library, plan_entry
from cloudforge.priorities_api import Preview, _figures, _result
from cloudforge.projects_store import StoreDep
from cloudforge.store import Conflict, NotFound, ProjectState

router = APIRouter(tags=["library"])


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cloud: Literal["aws", "azure", "gcp"] = "aws"


class ApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: int


def _entry(catalog: Catalog, entry_id: str) -> Entry:
    entry = load_library(catalog).get(entry_id)
    if entry is None:
        raise HTTPException(404, f"no library entry {entry_id}")
    return entry


@router.get("/v1/library", dependencies=[Depends(current_user)])
def library(catalog: CatalogDep) -> list[Entry]:
    return list(load_library(catalog).values())


@router.post(
    "/v1/projects/{project_id}/library/{entry_id}/preview",
    dependencies=[*VIEWER, charge("engines", 2)],
)
def preview(
    project_id: str, entry_id: str, body: PreviewRequest, store: StoreDep, catalog: CatalogDep
) -> Preview:
    entry = _entry(catalog, entry_id)
    try:
        state = store.get(project_id)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    planned = plan_entry(state.ir, catalog, entry)
    before = outlook(state.ir, catalog, body.cloud)
    after = outlook(_result(state.ir, catalog, planned.ops), catalog, body.cloud)
    ranking = list(state.ir.requirements.priorities)
    stops = priorities.blockers(after.findings, catalog, ranking)
    return Preview(
        base_version=state.version,
        changes=planned.changes or ["Records the decision to adopt this principle."],
        not_covered=planned.not_covered + ([after.unchecked] if after.unchecked else []),
        before=_figures(before),
        after=_figures(after),
        blockers=[f"{f.title}: {f.detail}" for f in stops],
    )


@router.post(
    "/v1/projects/{project_id}/library/{entry_id}/apply",
    dependencies=[*EDITOR, charge("edits")],
)
def apply(
    project_id: str, entry_id: str, body: ApplyRequest, store: StoreDep, catalog: CatalogDep
) -> ProjectState:
    entry = _entry(catalog, entry_id)
    try:
        state = store.get(project_id)
        if state.version != body.base_version:
            raise Conflict("the design changed since the preview; preview it again")
        planned = plan_entry(state.ir, catalog, entry)
        if not planned.ops:
            return state  # already adopted and nothing left to change
        return store.append(project_id, state.version, _result(state.ir, catalog, planned.ops))
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    except Conflict as error:
        raise HTTPException(409, str(error)) from error
