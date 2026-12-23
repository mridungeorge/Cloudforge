"""Project routes: versioned designs edited only through operations."""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from cloudforge import ratelimit
from cloudforge.agent.patterns import PatternError, pattern_ops
from cloudforge.auth import EDITOR, OWNER, VIEWER, CurrentUser, Role, charge, normal_email
from cloudforge.catalog.loader import Catalog
from cloudforge.deps import CatalogDep
from cloudforge.ir.models import ArchitectureIR, Id, Placement, Project, Text
from cloudforge.ir.ops import Op, OpError, apply_ops
from cloudforge.ir.validate import validate_graph
from cloudforge.projects_store import StoreDep, get_store
from cloudforge.store import Conflict, NotFound, ProjectState, ProjectSummary, VersionInfo

router = APIRouter(prefix="/v1/projects")


class NewProject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Text
    ir: ArchitectureIR | None = None
    template: str | None = None
    region: Id = "au_east"
    environment: Id = "prod"


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: int
    ops: list[Op] = Field(min_length=1, max_length=500)


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    x: float
    y: float
    width: float | None = None
    height: float | None = None


Layout = Annotated[dict[str, Position], Field(max_length=1001)]


def _blank(name: str, region: str = "au_east", environment: str = "prod") -> ArchitectureIR:
    return ArchitectureIR(
        schema_version="1.0",
        project=Project(name=name, environment=environment, owner="unassigned"),
        placement=Placement(primary_region=region),
    )


def _with_template(ir: ArchitectureIR, template: str, catalog: Catalog) -> ArchitectureIR:
    """The design with a reference pattern's parts added."""
    try:
        return apply_ops(ir, pattern_ops(ir, catalog, template, {}), catalog)
    except (PatternError, OpError) as error:
        raise HTTPException(422, {"issues": [i.model_dump() for i in error.issues]}) from error


def _found(error: NotFound) -> HTTPException:
    return HTTPException(404, f"not found: {error}")


@router.post("", status_code=201, dependencies=[charge("projects")])
def create_project(
    body: NewProject, store: StoreDep, catalog: CatalogDep, user: CurrentUser
) -> ProjectState:
    # The engines trust a stored design, so a new one is checked like an edit is.
    ir = body.ir or _blank(body.name, body.region, body.environment)
    if body.ir is None and body.template:
        ir = _with_template(ir, body.template, catalog)
    if issues := validate_graph(ir, catalog):
        raise HTTPException(422, {"issues": [i.model_dump() for i in issues]})
    return store.create(body.name, ir, user.id)


@router.get("")
def list_projects(store: StoreDep, user: CurrentUser) -> list[ProjectSummary]:
    return store.list_projects(user.id)


@router.get("/{project_id}", dependencies=VIEWER)
def get_project(project_id: str, store: StoreDep) -> ProjectState:
    try:
        return store.get(project_id)
    except NotFound as error:
        raise _found(error) from error


@router.get("/{project_id}/versions", dependencies=VIEWER)
def list_versions(project_id: str, store: StoreDep) -> list[VersionInfo]:
    try:
        return store.versions(project_id)
    except NotFound as error:
        raise _found(error) from error


class AuditEntry(BaseModel):
    actor: str | None
    action: str
    detail: dict[str, Any]
    at: str


@router.get("/{project_id}/audit", dependencies=VIEWER)
def audit_log(project_id: str, store: StoreDep) -> list[AuditEntry]:
    try:
        return [AuditEntry(**row) for row in store.audit_log(project_id)]
    except NotFound as error:
        raise _found(error) from error


@router.post("/{project_id}/ops", dependencies=[*EDITOR, charge("edits")])
def edit_project(project_id: str, body: Edit, store: StoreDep, catalog: CatalogDep) -> ProjectState:
    try:
        current = store.get(project_id)
        if current.version != body.base_version:
            raise Conflict(f"the design moved on to version {current.version}")
        return store.append(project_id, body.base_version, apply_ops(current.ir, body.ops, catalog))
    except NotFound as error:
        raise _found(error) from error
    except Conflict as error:
        raise HTTPException(409, str(error)) from error
    except OpError as error:
        raise HTTPException(422, {"issues": [i.model_dump() for i in error.issues]}) from error


class ApplyTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: int
    template: str


@router.post("/{project_id}/template", dependencies=[*EDITOR, charge("edits")])
def apply_template(
    project_id: str, body: ApplyTemplate, store: StoreDep, catalog: CatalogDep
) -> ProjectState:
    try:
        current = store.get(project_id)
        if current.version != body.base_version:
            raise Conflict(f"the design moved on to version {current.version}")
        changed = _with_template(current.ir, body.template, catalog)
        return store.append(project_id, body.base_version, changed)
    except NotFound as error:
        raise _found(error) from error
    except Conflict as error:
        raise HTTPException(409, str(error)) from error


@router.post("/{project_id}/undo", dependencies=[*EDITOR, charge("edits")])
def undo(project_id: str, store: StoreDep) -> ProjectState:
    try:
        return store.undo(project_id)
    except NotFound as error:
        raise _found(error) from error


@router.post("/{project_id}/redo", dependencies=[*EDITOR, charge("edits")])
def redo(project_id: str, store: StoreDep) -> ProjectState:
    try:
        return store.redo(project_id)
    except NotFound as error:
        raise _found(error) from error


@router.put("/{project_id}/versions/{version}/layout", status_code=204, dependencies=EDITOR)
def save_layout(project_id: str, version: int, layout: Layout, store: StoreDep) -> Response:
    try:
        store.set_layout(
            project_id, version, {k: v.model_dump(exclude_none=True) for k, v in layout.items()}
        )
    except NotFound as error:
        raise _found(error) from error
    return Response(status_code=204)


class Member(BaseModel):
    user_id: str
    email: str
    role: Role


class MemberChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254)
    role: Role

    @field_validator("email")
    @classmethod
    def normal(cls, value: str) -> str:
        return normal_email(value)


@router.get("/{project_id}/members", dependencies=VIEWER)
def list_members(project_id: str, store: StoreDep) -> list[Member]:
    return [Member(**row) for row in store.members(project_id)]


@router.put("/{project_id}/members", dependencies=OWNER)
def set_member(
    project_id: str, body: MemberChange, store: StoreDep, user: CurrentUser
) -> list[Member]:
    # Any signed-in person can own a project, so the lookup below can test whether an email has
    # an account; the limit keeps that slow.
    ratelimit.check("auth", f"members:{user.id}")
    found = store.find_user(project_id, body.email)
    if found is None:
        raise HTTPException(404, "nobody has signed up with that email yet")
    try:
        store.set_member(project_id, found, body.role)
    except Conflict as error:
        raise HTTPException(409, str(error)) from error
    return list_members(project_id, store)


@router.delete("/{project_id}/members/{user_id}", status_code=204, dependencies=OWNER)
def remove_member(project_id: str, user_id: str, store: StoreDep) -> Response:
    try:
        store.set_member(project_id, user_id, None)
    except Conflict as error:
        raise HTTPException(409, str(error)) from error
    return Response(status_code=204)


__all__ = ["StoreDep", "get_store", "router"]
