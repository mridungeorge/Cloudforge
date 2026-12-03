"""Lab results pasted back into a project as blueprint evidence (brief section 15)."""

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from cloudforge import ratelimit
from cloudforge.auth import EDITOR, VIEWER, CurrentUser
from cloudforge.lab_evidence import MAX_CHARS, Attached, describe, parse
from cloudforge.projects import StoreDep
from cloudforge.store import NotFound

router = APIRouter(prefix="/v1")


class Paste(BaseModel):
    text: str = Field(max_length=MAX_CHARS)


class Added(BaseModel):
    added: int
    skipped: int
    version: int


class Row(BaseModel):
    at: str
    version: int
    drill: str
    target: str
    result: str
    measured: str


@router.get("/projects/{project_id}/lab-evidence", dependencies=VIEWER)
def list_evidence(project_id: str, store: StoreDep) -> list[Row]:
    try:
        pastes = [Attached.model_validate(p) for p in store.lab_results(project_id)]
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    return [
        Row(at=r.at, version=p.version, drill=r.drill, target=r.target, result=r.result,
            measured=describe(r))
        for p in pastes
        for r in p.results
    ]  # fmt: skip


@router.post("/projects/{project_id}/lab-evidence", dependencies=EDITOR)
def add_evidence(project_id: str, body: Paste, user: CurrentUser, store: StoreDep) -> Added:
    """Keep only well-formed lab result lines about this design; the rest is dropped unread."""
    ratelimit.check("lab", user.id)
    try:
        project = store.get(project_id)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    found, skipped = parse(body.text, project.ir)
    if not found:
        raise HTTPException(
            422,
            "No lab results found. Paste the lines `./lab.sh results` prints; each starts with "
            "cloudforge-lab and names a component of this design.",
        )
    results: list[dict[str, Any]] = [r.model_dump() for r in found]
    store.add_lab_results(project_id, project.version, results)
    store.record(project_id, "lab.evidence_added", results=len(found), version=project.version)
    return Added(added=len(found), skipped=skipped, version=project.version)


@router.delete("/projects/{project_id}/lab-evidence", status_code=204, dependencies=EDITOR)
def clear_evidence(project_id: str, store: StoreDep) -> None:
    try:
        store.clear_lab_results(project_id)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    store.record(project_id, "lab.evidence_cleared")
