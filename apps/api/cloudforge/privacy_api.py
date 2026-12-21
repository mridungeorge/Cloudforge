"""A person's own data: export it, or delete the account (NFR-16, Privacy Act obligations).

Export holds every project the person can open with their role, the current design, the version
list, members and chat history. Deleting the account removes every project they alone own, then
the account; projects with another owner, and other people's projects, stay. The audit log is
append-only and keeps its rows (DECISIONS.md).
"""

import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from cloudforge import ratelimit
from cloudforge.auth import COOKIE, REFRESH_COOKIE, CurrentUser
from cloudforge.projects import StoreDep

router = APIRouter(prefix="/v1/auth")


@router.get("/me/export")
def export_my_data(user: CurrentUser, store: StoreDep) -> Response:
    ratelimit.check("export", user.id)
    projects: list[dict[str, Any]] = []
    for summary in store.list_projects(user.id):
        # AI projects live in the same store under their own design type (audit X-d7587e87e9).
        state = store.ai_get(summary.id) if summary.domain == "ai" else store.get(summary.id)
        projects.append(
            {
                "id": summary.id,
                "domain": summary.domain,
                "name": summary.name,
                "created_at": summary.created_at,
                "role": store.role(summary.id, user.id),
                "version": state.version,
                "design": state.ir.model_dump(mode="json"),
                "layout": state.layout,
                "versions": [v.model_dump() for v in store.versions(summary.id)],
                "members": store.members(summary.id),
                "chat": store.messages(summary.id),
            }
        )
    body = {
        "exported_at": datetime.now(UTC).isoformat(),
        "account": {"id": user.id, "email": user.email},
        "projects": projects,
    }
    return Response(
        json.dumps(body, indent=2, default=str),
        media_type="application/json",
        headers={"content-disposition": 'attachment; filename="cloudforge-my-data.json"'},
    )


class Deletion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_email: str = Field(max_length=254)


@router.delete("/me", status_code=204)
def delete_my_account(
    body: Deletion, request: Request, user: CurrentUser, store: StoreDep
) -> Response:
    ratelimit.check("auth", f"delete:{user.id}")
    if body.confirm_email.strip().lower() != user.email.lower():
        raise HTTPException(422, "type your account's email to confirm")
    for summary in store.list_projects(user.id):
        if store.role(summary.id, user.id) != "owner":
            continue
        owners = [m for m in store.members(summary.id) if m["role"] == "owner"]
        if all(m["user_id"] == user.id for m in owners):
            store.delete_project(summary.id)
    store.delete_user(user.id)  # sessions and memberships go with it
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path="/")
    return response
