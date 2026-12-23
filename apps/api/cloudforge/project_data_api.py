"""Customer data per project: export it, delete it, and keep it only as long as the retention
settings say (brief section 20; NFR-16).

Customer data is the project, its design versions, layouts, chat history, model call logs, lab
evidence, comments, members and audit log. Reference data (catalog, prices, SLA table) is not
part of it.
Only an owner can export or delete a project. The audit log is append-only and keeps its rows
after a delete (DECISIONS.md), so the deletion itself stays on record.
"""

import json
import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from cloudforge import ratelimit
from cloudforge.auth import OWNER, CurrentUser
from cloudforge.projects import StoreDep
from cloudforge.store import AiProjectState, NotFound, ProjectState

router = APIRouter(prefix="/v1/projects")

# Retention, in days. Set per deployment; `tasks.py purge` (or the worker) applies them.
DEFAULT_CHAT_DAYS = 365
DEFAULT_CALL_DAYS = 400


def retention_days() -> dict[str, int]:
    return {
        "chat_messages": int(os.environ.get("CLOUDFORGE_RETAIN_CHAT_DAYS", DEFAULT_CHAT_DAYS)),
        "llm_calls": int(os.environ.get("CLOUDFORGE_RETAIN_CALL_DAYS", DEFAULT_CALL_DAYS)),
    }


def cutoffs(now: datetime | None = None) -> tuple[str, str]:
    now = now or datetime.now(UTC)
    days = retention_days()
    if min(days.values()) < 1:
        raise ValueError("retention must be at least one day")
    chat = (now - timedelta(days=days["chat_messages"])).isoformat()
    calls = (now - timedelta(days=days["llm_calls"])).isoformat()
    return chat, calls


Found = tuple[ProjectState | AiProjectState, Callable[[str, int], Any]]


def _either(store: Any, project_id: str) -> Found:
    """A cloud or an AI design, and how to read one of its versions: both live under
    /v1/projects for export and deletion (Decision 259)."""
    try:
        return store.get(project_id), store.version_ir
    except NotFound:
        return store.ai_get(project_id), store.ai_version_ir


@router.get("/{project_id}/data", dependencies=OWNER)
def export_project_data(project_id: str, user: CurrentUser, store: StoreDep) -> Response:
    """Every piece of customer data the project holds, as one JSON file."""
    ratelimit.check("export", user.id)
    try:
        state, version_ir = _either(store, project_id)
        versions = [
            v.model_dump() | {"design": version_ir(project_id, v.version).model_dump(mode="json")}
            for v in store.versions(project_id)
        ]
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    body: dict[str, Any] = {
        "exported_at": datetime.now(UTC).isoformat(),
        "project": {"id": state.id, "name": state.name, "version": state.version},
        "design": state.ir.model_dump(mode="json"),
        "layout": state.layout,
        "versions": versions,
        "members": store.members(project_id),
        "chat": store.messages(project_id),
        "model_calls": store.llm_calls(project_id),
        "lab_evidence": store.lab_results(project_id),
        "comments": store.comments(project_id),
        "audit_log": store.audit_log(project_id),
        "retention_days": retention_days(),
    }
    store.record(project_id, "project.exported")
    return Response(
        json.dumps(body, indent=2, default=str),
        media_type="application/json",
        headers={"content-disposition": f'attachment; filename="cloudforge-{project_id}.json"'},
    )


class ProjectDeletion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_name: str = Field(max_length=200)


@router.delete("/{project_id}", status_code=204, dependencies=OWNER)
def delete_project(
    project_id: str, body: ProjectDeletion, user: CurrentUser, store: StoreDep
) -> Response:
    """Delete the project and everything that cascades from it."""
    ratelimit.check("auth", f"delete-project:{user.id}")
    try:
        state, _ = _either(store, project_id)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    if body.confirm_name.strip() != state.name.strip():
        raise HTTPException(422, "type the project's name to confirm")
    store.delete_project(project_id)
    return Response(status_code=204)
