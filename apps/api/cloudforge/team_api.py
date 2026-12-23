"""Comments on a design, and approval before it is exported (Decision 254).

Approval is kept in the audit log, which nobody can edit: an entry names the person and the exact
version, so any change needs a new approval. Nobody approves a version they made themselves.
"""

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from cloudforge import ratelimit
from cloudforge.auth import EDITOR, OWNER, VIEWER, CurrentUser
from cloudforge.projects import StoreDep
from cloudforge.store import AiProjectState, NotFound, ProjectState, Store
from cloudforge.supabase import SupabaseStore

router = APIRouter(prefix="/v1/projects/{project_id}", tags=["team"])

MAX_COMMENTS = 1000
"""Open comments a design holds. Resolving one frees its place, so viewers filling the list
cannot shut comments off for good; editors clear it by resolving."""
MAX_ALL_COMMENTS = 10_000
"""Every comment, resolved or not, so storage stays bounded."""
_MADE = {"project.created", "ir_version.created"}
AnyStore = Store | SupabaseStore


class NewComment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)
    node_id: str | None = Field(default=None, max_length=63)

    @field_validator("text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("write something first")
        return value.strip()


class Comment(BaseModel):
    id: str
    node_id: str | None
    author: str | None
    text: str
    resolved: bool
    created_at: str


class Resolve(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resolved: bool


class Approval(BaseModel):
    required: bool
    version: int
    approved_by: list[str]
    made_by: str | None
    """Who made this version. They cannot approve it."""


class Require(BaseModel):
    model_config = ConfigDict(extra="forbid")
    required: bool


class Approve(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int


def _found(error: NotFound) -> HTTPException:
    return HTTPException(404, f"not found: {error}")


def _head(store: AnyStore, project_id: str) -> tuple[int, set[str]]:
    """The current version and its part ids, for a cloud or an AI design (Decision 259)."""
    state: ProjectState | AiProjectState
    try:
        state = store.get(project_id)
    except NotFound:
        state = store.ai_get(project_id)
    return state.version, {n.id for n in state.ir.nodes}


@router.get("/comments", dependencies=VIEWER)
def list_comments(project_id: str, store: StoreDep) -> list[Comment]:
    try:
        return [Comment.model_validate(c) for c in store.comments(project_id)]
    except NotFound as error:
        raise _found(error) from error


@router.post("/comments", status_code=201, dependencies=VIEWER)
def add_comment(
    project_id: str, body: NewComment, user: CurrentUser, store: StoreDep
) -> list[Comment]:
    """Anyone who can see the design can comment on it."""
    ratelimit.check("comments", user.id)
    try:
        if body.node_id and body.node_id not in _head(store, project_id)[1]:
            raise HTTPException(422, f"there is no part '{body.node_id}' in this design")
        held = store.comments(project_id)
        if sum(not c["resolved"] for c in held) >= MAX_COMMENTS:
            raise HTTPException(
                409, f"this design has {MAX_COMMENTS} open comments; resolve some to add more"
            )
        if len(held) >= MAX_ALL_COMMENTS:
            raise HTTPException(409, f"a design keeps at most {MAX_ALL_COMMENTS} comments")
        store.add_comment(project_id, body.node_id, body.text)
    except NotFound as error:
        raise _found(error) from error
    return list_comments(project_id, store)


@router.put("/comments/{comment_id}", dependencies=EDITOR)
def resolve_comment(
    project_id: str, comment_id: str, body: Resolve, store: StoreDep
) -> list[Comment]:
    try:
        store.resolve_comment(project_id, comment_id, body.resolved)
    except NotFound as error:
        raise _found(error) from error
    return list_comments(project_id, store)


def _approval(store: AnyStore, project_id: str, version: int) -> Approval:
    required, made_by = False, None
    approved: list[str] = []
    for entry in store.audit_log(project_id):
        detail: dict[str, Any] = entry["detail"]
        if entry["action"] == "approval.required":
            required = bool(detail.get("required"))
        elif detail.get("version") != version:
            continue
        elif entry["action"] in _MADE:
            made_by = entry["actor"]
        elif entry["action"] == "design.approved" and entry["actor"]:
            approved.append(entry["actor"])
    return Approval(
        required=required,
        version=version,
        approved_by=list(dict.fromkeys(approved)),
        made_by=made_by,
    )


def export_block(store: AnyStore, project_id: str, version: int) -> str | None:
    """Why this version may not be exported yet, or None."""
    approval = _approval(store, project_id, version)
    if approval.required and not approval.approved_by:
        return (
            f"This design needs an approval before it is exported. Version {version} has none: ask "
            "another member to open Review and approve it."
        )
    return None


@router.get("/approval", dependencies=VIEWER)
def approval(project_id: str, store: StoreDep) -> Approval:
    try:
        return _approval(store, project_id, _head(store, project_id)[0])
    except NotFound as error:
        raise _found(error) from error


@router.put("/approval", dependencies=OWNER)
def require_approval(project_id: str, body: Require, store: StoreDep) -> Approval:
    """An owner turns the rule on or off; the audit log keeps who and when."""
    try:
        if body.required and len(store.members(project_id)) < 2:
            raise HTTPException(409, "Add another member first: nobody can approve their own work.")
        store.record(project_id, "approval.required", required=body.required)
        return _approval(store, project_id, _head(store, project_id)[0])
    except NotFound as error:
        raise _found(error) from error


@router.post("/approval", dependencies=EDITOR)
def approve(project_id: str, body: Approve, user: CurrentUser, store: StoreDep) -> Approval:
    try:
        current = _head(store, project_id)[0]
        if body.version != current:
            raise HTTPException(409, f"The design moved on to version {current}. Look at it again.")
        if _approval(store, project_id, current).made_by == user.email:
            raise HTTPException(403, "You made this version, so someone else has to approve it.")
        store.record(project_id, "design.approved", version=current)
        return _approval(store, project_id, current)
    except NotFound as error:
        raise _found(error) from error
