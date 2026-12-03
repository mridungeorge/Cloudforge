"""Project routes: versioned designs edited only through operations."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from cloudforge.deps import ROOT, CatalogDep
from cloudforge.ir.models import ArchitectureIR, Placement, Project, Text
from cloudforge.ir.ops import Op, OpError, apply_ops
from cloudforge.store import Conflict, NotFound, ProjectState, ProjectSummary, Store, VersionInfo

router = APIRouter(prefix="/v1/projects")


@lru_cache
def get_store() -> Store:
    default = ROOT / ".data" / "cloudforge.db"
    return Store(Path(os.environ.get("CLOUDFORGE_DB", default)))


StoreDep = Annotated[Store, Depends(get_store)]


class NewProject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Text
    ir: ArchitectureIR | None = None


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


def _blank(name: str) -> ArchitectureIR:
    return ArchitectureIR(
        schema_version="1.0",
        project=Project(name=name, environment="prod", owner="unassigned"),
        placement=Placement(primary_region="au_east"),
    )


def _found(error: NotFound) -> HTTPException:
    return HTTPException(404, f"not found: {error}")


@router.post("", status_code=201)
def create_project(body: NewProject, store: StoreDep) -> ProjectState:
    return store.create(body.name, body.ir or _blank(body.name))


@router.get("")
def list_projects(store: StoreDep) -> list[ProjectSummary]:
    return store.list_projects()


@router.get("/{project_id}")
def get_project(project_id: str, store: StoreDep) -> ProjectState:
    try:
        return store.get(project_id)
    except NotFound as error:
        raise _found(error) from error


@router.get("/{project_id}/versions")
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


@router.get("/{project_id}/audit")
def audit_log(project_id: str, store: StoreDep) -> list[AuditEntry]:
    try:
        return [AuditEntry(**row) for row in store.audit_log(project_id)]
    except NotFound as error:
        raise _found(error) from error


@router.post("/{project_id}/ops")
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


@router.post("/{project_id}/undo")
def undo(project_id: str, store: StoreDep) -> ProjectState:
    try:
        return store.undo(project_id)
    except NotFound as error:
        raise _found(error) from error


@router.post("/{project_id}/redo")
def redo(project_id: str, store: StoreDep) -> ProjectState:
    try:
        return store.redo(project_id)
    except NotFound as error:
        raise _found(error) from error


@router.put("/{project_id}/versions/{version}/layout", status_code=204)
def save_layout(project_id: str, version: int, layout: Layout, store: StoreDep) -> Response:
    try:
        store.set_layout(
            project_id, version, {k: v.model_dump(exclude_none=True) for k, v in layout.items()}
        )
    except NotFound as error:
        raise _found(error) from error
    return Response(status_code=204)
