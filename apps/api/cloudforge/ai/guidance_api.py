"""Priorities, library, learning path (AFR-12), hosting hand-off (AFR-13), lab evidence (AFR-14)."""

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from cloudforge import ratelimit
from cloudforge.ai import priorities
from cloudforge.ai.catalog import AiCatalog
from cloudforge.ai.deps import AiCatalogDep
from cloudforge.ai.graph import Design
from cloudforge.ai.hosting import hosting_design
from cloudforge.ai.lab_evidence import MAX_CHARS, AttachedEvals
from cloudforge.ai.lab_evidence import parse as parse_evals
from cloudforge.ai.lenses import load_lens
from cloudforge.ai.library import (
    AiEntry,
    LearningPath,
    credits,
    learning_path,
    load_ai_library,
    plan_entry,
)
from cloudforge.ai.models import AiIR, AiPriority, Lens
from cloudforge.ai.ops import AiOpList, apply_ai_ops
from cloudforge.ai.priorities import AiProfile, load_ai_profiles
from cloudforge.ai.review import AiFinding, evaluate
from cloudforge.auth import EDITOR, VIEWER, CurrentUser, charge
from cloudforge.deps import CatalogDep
from cloudforge.ir.ops import OpError
from cloudforge.library import Link
from cloudforge.priorities import Plan
from cloudforge.projects_store import StoreDep
from cloudforge.store import AiProjectState, Conflict, NotFound

router = APIRouter(prefix="/v1/ai", tags=["ai guidance"])


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Ranking(_Body):
    priorities: list[AiPriority] = Field(max_length=3)
    lens: Lens = "direct"


class ApplyRanking(_Body):
    priorities: list[AiPriority] = Field(max_length=3)
    base_version: int


class EntryPreview(_Body):
    lens: Lens = "direct"


class ApplyEntry(_Body):
    base_version: int


class AiFigures(BaseModel):
    monthly_usd: Decimal
    complete: bool
    high: int
    findings: list[str]


class AiPreview(BaseModel):
    base_version: int
    changes: list[str]
    not_covered: list[str]
    before: AiFigures
    after: AiFigures
    blockers: list[str]


class AiLibrary(BaseModel):
    credits: list[Link]
    entries: list[AiEntry]


def _state(store: Any, project_id: str) -> AiProjectState:
    try:
        state: AiProjectState = store.ai_get(project_id)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    return state


def _result(ir: AiIR, catalog: AiCatalog, ops: list[dict[str, Any]]) -> AiIR:
    try:
        return apply_ai_ops(ir, AiOpList.validate_python(ops), catalog)
    except OpError as error:
        raise HTTPException(422, {"issues": [i.model_dump() for i in error.issues]}) from None


def _review(ir: AiIR, catalog: AiCatalog, lens: Lens) -> tuple[AiFigures, list[AiFinding]]:
    found = evaluate(Design(ir, catalog), load_lens(catalog, lens))
    figures = AiFigures(
        monthly_usd=found.cost.monthly_usd,
        complete=found.cost.complete,
        high=found.review.high,
        findings=[f"{f.severity}: {f.title}" for f in found.review.findings],
    )
    return figures, found.review.findings


def _preview(state: AiProjectState, catalog: AiCatalog, planned: Plan, lens: Lens) -> AiPreview:
    changed = _result(state.ir, catalog, planned.ops)
    before, _ = _review(state.ir, catalog, lens)
    after, findings = _review(changed, catalog, lens)
    stops = priorities.blockers(findings, catalog, changed.requirements.priorities)
    return AiPreview(
        base_version=state.version,
        changes=planned.changes,
        not_covered=planned.not_covered,
        before=before,
        after=after,
        blockers=[f"{f.title}: {f.detail}" for f in stops],
    )


def _apply(store: Any, project_id: str, base: int, catalog: AiCatalog, make: Any) -> AiProjectState:
    state = _state(store, project_id)
    if state.version != base:
        raise HTTPException(409, "the design changed since the preview; preview it again")
    planned: Plan = make(state.ir)
    if not planned.ops:
        return state
    try:
        saved: AiProjectState = store.ai_append(
            project_id, state.version, _result(state.ir, catalog, planned.ops)
        )
    except Conflict as error:
        raise HTTPException(409, str(error)) from error
    return saved


@router.get("/profiles")
def profiles(catalog: AiCatalogDep) -> list[AiProfile]:
    return list(load_ai_profiles(catalog).values())


@router.post(
    "/projects/{project_id}/priorities/preview", dependencies=[*VIEWER, charge("engines", 2)]
)
def preview_ranking(
    project_id: str, body: Ranking, store: StoreDep, catalog: AiCatalogDep
) -> AiPreview:
    state = _state(store, project_id)
    planned = priorities.plan(state.ir, catalog, body.priorities)
    return _preview(state, catalog, planned, body.lens)


@router.post("/projects/{project_id}/priorities/apply", dependencies=[*EDITOR, charge("edits")])
def apply_ranking(
    project_id: str, body: ApplyRanking, store: StoreDep, catalog: AiCatalogDep
) -> AiProjectState:
    return _apply(
        store,
        project_id,
        body.base_version,
        catalog,
        lambda ir: priorities.plan(ir, catalog, body.priorities),
    )


def _entry(catalog: AiCatalog, entry_id: str) -> AiEntry:
    entry = load_ai_library(catalog).get(entry_id)
    if entry is None:
        raise HTTPException(404, f"no library entry {entry_id}")
    return entry


@router.get("/library")
def library(catalog: AiCatalogDep) -> AiLibrary:
    return AiLibrary(credits=credits(catalog), entries=list(load_ai_library(catalog).values()))


@router.post(
    "/projects/{project_id}/library/{entry_id}/preview",
    dependencies=[*VIEWER, charge("engines", 2)],
)
def preview_entry(
    project_id: str, entry_id: str, body: EntryPreview, store: StoreDep, catalog: AiCatalogDep
) -> AiPreview:
    entry = _entry(catalog, entry_id)
    state = _state(store, project_id)
    return _preview(state, catalog, plan_entry(state.ir, catalog, entry), body.lens)


@router.post(
    "/projects/{project_id}/library/{entry_id}/apply",
    dependencies=[*EDITOR, charge("edits")],
)
def apply_entry(
    project_id: str, entry_id: str, body: ApplyEntry, store: StoreDep, catalog: AiCatalogDep
) -> AiProjectState:
    entry = _entry(catalog, entry_id)
    return _apply(
        store, project_id, body.base_version, catalog, lambda ir: plan_entry(ir, catalog, entry)
    )


@router.get("/projects/{project_id}/learning-path", dependencies=[*VIEWER, charge("engines", 2)])
def path(
    project_id: str, store: StoreDep, catalog: AiCatalogDep, lens: Lens = "direct"
) -> LearningPath:
    """The curriculum lessons behind this design, in order. Lessons are linked, not copied."""
    state = _state(store, project_id)
    _, findings = _review(state.ir, catalog, lens)
    return learning_path(state.ir, catalog, {f.title: f.lessons for f in findings})


class Hosting(BaseModel):
    cloud_project_id: str
    ai: AiProjectState


@router.post(
    "/projects/{project_id}/hosting",
    status_code=201,
    dependencies=[*EDITOR, charge("projects")],
)
def design_hosting(
    project_id: str,
    store: StoreDep,
    catalog: AiCatalogDep,
    cloud: CatalogDep,
    user: CurrentUser,
    lens: Lens = "aws",
) -> Hosting:
    """Create the linked cloud design that hosts this AI design (AFR-13)."""
    if lens == "direct":
        raise HTTPException(422, "choose a cloud hosting option (aws, azure or gcp) first")
    state = _state(store, project_id)
    linked = state.ir.placement.hosting_project
    if linked:
        raise HTTPException(409, f"this design is already hosted by project {linked}")
    made = store.create(
        f"{state.ir.project.name} hosting",
        hosting_design(Design(state.ir, catalog), cloud, load_lens(catalog, lens), project_id),
        user.id,
    )
    ir = state.ir.model_copy(deep=True)
    ir.placement.hosting_project = made.id
    ir.placement.hosting = "cloud_platform"
    try:
        saved: AiProjectState = store.ai_append(project_id, state.version, ir)
    except Conflict as error:
        # Another request linked a hosting design first: remove the one made here, so a double
        # click does not leave a cloud design that nothing points at.
        store.delete_project(made.id)
        raise HTTPException(409, str(error)) from error
    store.record(project_id, "hosting.created", id=made.id, lens=lens)
    return Hosting(cloud_project_id=made.id, ai=saved)


# -- lab evidence (AFR-14): the same store table as cloud lab results


class EvalPaste(BaseModel):
    text: str = Field(max_length=MAX_CHARS)


class EvalsAdded(BaseModel):
    added: int
    skipped: int
    version: int


class EvalRow(BaseModel):
    at: str
    version: int
    suite: str
    measured: str


def stored_evals(store: Any, project_id: str) -> list[AttachedEvals]:
    try:
        return [AttachedEvals.model_validate(p) for p in store.lab_results(project_id)]
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error


@router.get("/projects/{project_id}/lab-evidence", dependencies=VIEWER)
def list_evals(project_id: str, store: StoreDep) -> list[EvalRow]:
    return [
        EvalRow(at=r.at, version=p.version, suite=r.suite, measured=r.describe())
        for p in stored_evals(store, project_id)
        for r in p.results
    ]


@router.post("/projects/{project_id}/lab-evidence", dependencies=EDITOR)
def add_evals(project_id: str, body: EvalPaste, user: CurrentUser, store: StoreDep) -> EvalsAdded:
    """Keep only well-formed live eval lines about this design; the rest is dropped unread."""
    ratelimit.check("lab", user.id)
    state = _state(store, project_id)
    found, skipped = parse_evals(body.text, state.ir)
    if not found:
        raise HTTPException(
            422,
            "No eval results found. Paste the cloudforge-ai-lab lines a live run of "
            "evals/run.py prints; each names an eval suite of this design.",
        )
    store.add_lab_results(project_id, state.version, [r.model_dump() for r in found])
    store.record(project_id, "lab.evidence_added", results=len(found), version=state.version)
    return EvalsAdded(added=len(found), skipped=skipped, version=state.version)


@router.delete("/projects/{project_id}/lab-evidence", status_code=204, dependencies=EDITOR)
def clear_evals(project_id: str, store: StoreDep) -> None:
    try:
        store.clear_lab_results(project_id)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    store.record(project_id, "lab.evidence_cleared")
