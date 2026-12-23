"""AI project routes: versioned designs edited only through operations (AFR-01, AFR-02).

Members, the audit log, layouts and deletion are shared with cloud projects under
/v1/projects, because they do not read the design.
"""

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from cloudforge.agent.patterns import PatternError
from cloudforge.ai.catalog import AiKindEntry
from cloudforge.ai.deps import AiCatalogDep
from cloudforge.ai.models import AiIR, AiPlacement
from cloudforge.ai.ops import AiOp, apply_ai_ops
from cloudforge.ai.patterns import AiPattern, ai_pattern_ops, load_ai_patterns
from cloudforge.ai.schema import ai_ir_json_schema
from cloudforge.ai.validate import validate_ai
from cloudforge.auth import EDITOR, VIEWER, CurrentUser, charge
from cloudforge.ir.models import Project, Text
from cloudforge.ir.ops import OpError
from cloudforge.ir.validate import Issue
from cloudforge.projects_store import StoreDep
from cloudforge.store import AiProjectState, Conflict, NotFound

router = APIRouter(prefix="/v1/ai", tags=["ai"])


class NewAiProject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Text
    ir: AiIR | None = None


class AiEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: int
    ops: list[AiOp] = Field(min_length=1, max_length=500)


class ApplyPattern(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: int
    pattern_id: str
    params: dict[str, Any] = Field(default_factory=dict)


class AiCatalogView(BaseModel):
    version: str
    kinds: list[AiKindEntry]


class Validation(BaseModel):
    valid: bool
    issues: list[Issue]


def blank(name: str) -> AiIR:
    return AiIR(
        schema_version="1.0",
        domain="ai",
        project=Project(name=name, environment="prod", owner="unassigned"),
        placement=AiPlacement(primary_region="au_east"),
    )


def _found(error: NotFound) -> HTTPException:
    return HTTPException(404, f"not found: {error}")


@router.get("/ir/schema")
def schema() -> dict[str, Any]:
    return ai_ir_json_schema()


@router.post("/ir/normalize", response_model_exclude_none=False)
def normalize(ir: AiIR) -> AiIR:
    return ir


@router.post("/ir/validate")
def validate(ir: AiIR, catalog: AiCatalogDep) -> Validation:
    issues = validate_ai(ir, catalog)
    return Validation(valid=not issues, issues=issues)


@router.get("/catalog")
def catalog_view(catalog: AiCatalogDep) -> AiCatalogView:
    return AiCatalogView(version=catalog.version, kinds=list(catalog.kinds.values()))


@router.post("/projects", status_code=201, dependencies=[charge("projects")])
def create_project(
    body: NewAiProject, store: StoreDep, catalog: AiCatalogDep, user: CurrentUser
) -> AiProjectState:
    ir = body.ir or blank(body.name)
    if issues := validate_ai(ir, catalog):
        raise HTTPException(422, {"issues": [i.model_dump() for i in issues]})
    return store.ai_create(body.name, ir, user.id)


@router.get("/projects/{project_id}", dependencies=VIEWER)
def get_project(project_id: str, store: StoreDep) -> AiProjectState:
    try:
        return store.ai_get(project_id)
    except NotFound as error:
        raise _found(error) from error


@router.post("/projects/{project_id}/ops", dependencies=[*EDITOR, charge("edits")])
def edit_project(
    project_id: str, body: AiEdit, store: StoreDep, catalog: AiCatalogDep
) -> AiProjectState:
    try:
        current = store.ai_get(project_id)
        if current.version != body.base_version:
            raise Conflict(f"the design moved on to version {current.version}")
        changed = apply_ai_ops(current.ir, body.ops, catalog)
        return store.ai_append(project_id, body.base_version, changed)
    except NotFound as error:
        raise _found(error) from error
    except Conflict as error:
        raise HTTPException(409, str(error)) from error
    except OpError as error:
        raise HTTPException(422, {"issues": [i.model_dump() for i in error.issues]}) from error


@router.get("/patterns")
def patterns(catalog: AiCatalogDep) -> list[AiPattern]:
    return list(load_ai_patterns(catalog.root).values())


@router.post("/projects/{project_id}/patterns", dependencies=[*EDITOR, charge("edits")])
def apply_pattern(
    project_id: str, body: ApplyPattern, store: StoreDep, catalog: AiCatalogDep
) -> AiProjectState:
    """Add a reference pattern to the design as one undoable step (AFR-09)."""
    try:
        current = store.ai_get(project_id)
        if current.version != body.base_version:
            raise Conflict(f"the design moved on to version {current.version}")
        ops = ai_pattern_ops(current.ir, catalog, body.pattern_id, body.params)
        changed = apply_ai_ops(current.ir, ops, catalog)
        return store.ai_append(project_id, body.base_version, changed)
    except NotFound as error:
        raise _found(error) from error
    except Conflict as error:
        raise HTTPException(409, str(error)) from error
    except (OpError, PatternError) as error:
        raise HTTPException(422, {"issues": [i.model_dump() for i in error.issues]}) from error


@router.post("/projects/{project_id}/undo", dependencies=[*EDITOR, charge("edits")])
def undo(project_id: str, store: StoreDep) -> AiProjectState:
    try:
        return store.ai_undo(project_id)
    except NotFound as error:
        raise _found(error) from error


@router.post("/projects/{project_id}/redo", dependencies=[*EDITOR, charge("edits")])
def redo(project_id: str, store: StoreDep) -> AiProjectState:
    try:
        return store.ai_redo(project_id)
    except NotFound as error:
        raise _found(error) from error
