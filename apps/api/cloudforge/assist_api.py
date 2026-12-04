"""Routes for the fixed-workflow model tasks and the operations view (brief sections 17 and 18).

Each route checks the project's monthly model budget first, and logs every call in llm_calls with
its task, prompt version and a trace id. None of them changes the design: they return proposals
and findings for the user to accept.
"""

import json
import os
import threading
import uuid
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from cloudforge import ratelimit
from cloudforge.agent.api import NO_CREDENTIALS, LLMDep
from cloudforge.assist import call_row, critic, requirements
from cloudforge.assist.review import deep_review
from cloudforge.auth import EDITOR, CurrentUser
from cloudforge.deps import ROOT, CatalogDep
from cloudforge.llm.client import LLMClient, LLMError, Turn
from cloudforge.metrics import summarise
from cloudforge.projects import StoreDep
from cloudforge.store import NotFound, ProjectState, Store
from cloudforge.supabase import SupabaseStore

AnyStore = Store | SupabaseStore

router = APIRouter(prefix="/v1")
MAX_BRIEF = 200_000
_critiques: "OrderedDict[tuple[str, int], dict[str, Any]]" = OrderedDict()
_lock = threading.Lock()
KEPT = 200


def _start(project_id: str, user_id: str, store: AnyStore, llm: LLMClient | None) -> tuple[
    ProjectState, LLMClient
]:  # fmt: skip
    ratelimit.check("assist", user_id)
    try:
        project = store.get(project_id)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    if llm is None:
        raise HTTPException(503, NO_CREDENTIALS)
    budget = llm.config.budgets.per_project_month_usd
    if store.month_spend(project_id) >= budget:
        raise HTTPException(429, f"This project used its USD {budget} model budget this month.")
    return project, llm


def _log(
    store: AnyStore, project: ProjectState, task: str, version: str, turns: list[Turn], trace: str
) -> None:
    for turn in turns:
        store.add_llm_call(
            project.id,
            call_row(task, turn, version, trace)
            | {"ir_version_before": project.version, "ir_version_after": project.version},
        )


def _failed(store: AnyStore, project: ProjectState, task: str, error: LLMError, trace: str) -> None:
    store.add_llm_call(
        project.id,
        {
            "trace_id": trace,
            "task": task,
            "model": "",
            "cost_usd": str(error.cost_usd),
            "stop_reason": error.code,
            "ir_version_before": project.version,
            "ir_version_after": project.version,
        },
    )


def _unavailable(error: LLMError) -> HTTPException:
    return HTTPException(502, f"The model call failed ({error.code}): {error}")


# -- requirements_extract


class Brief(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_BRIEF)


@router.post("/projects/{project_id}/requirements/extract", dependencies=EDITOR)
def extract_requirements(
    project_id: str, body: Brief, user: CurrentUser, store: StoreDep, llm: LLMDep
) -> dict[str, Any]:
    project, client = _start(project_id, user.id, store, llm)
    trace = uuid.uuid4().hex
    try:
        found = requirements.extract(client, body.text)
    except LLMError as error:
        _failed(store, project, requirements.TASK, error, trace)
        raise _unavailable(error) from error
    _log(store, project, requirements.TASK, found.prompt_version, found.turns, trace)
    return {
        "version": project.version,
        "patch": found.patch,
        "evidence": found.evidence,
        "rejected": found.rejected,
        "conflicts": found.conflicts,
        "unplaced": found.unplaced,
        "cost_usd": str(sum((t.cost_usd for t in found.turns), start=Decimal(0))),
    }


# -- design_critic


@router.post("/projects/{project_id}/critique", dependencies=EDITOR)
def critique(
    project_id: str, user: CurrentUser, store: StoreDep, catalog: CatalogDep, llm: LLMDep
) -> dict[str, Any]:
    project, client = _start(project_id, user.id, store, llm)
    key = (project.id, project.version)
    with _lock:
        if key in _critiques:  # one critique per design version
            return _critiques[key]
    if not project.ir.nodes:
        raise HTTPException(422, "there is nothing to review yet")
    trace = uuid.uuid4().hex
    try:
        found = critic.critique(client, catalog, project.ir)
    except LLMError as error:
        _failed(store, project, critic.TASK, error, trace)
        raise _unavailable(error) from error
    _log(store, project, critic.TASK, found.prompt_version, found.turns, trace)
    result = {
        "version": project.version,
        "findings": [f.__dict__ for f in found.findings],
        "dropped": found.dropped,
    }
    with _lock:
        _critiques[key] = result
        while len(_critiques) > KEPT:
            _critiques.popitem(last=False)
    return result


# -- deep_review


@router.post("/projects/{project_id}/deep-review", dependencies=EDITOR)
def review(
    project_id: str, user: CurrentUser, store: StoreDep, catalog: CatalogDep, llm: LLMDep
) -> dict[str, Any]:
    project, client = _start(project_id, user.id, store, llm)
    if not project.ir.nodes:
        raise HTTPException(422, "there is nothing to review yet")
    trace = uuid.uuid4().hex
    done = deep_review(client, catalog, project.ir)
    _log(store, project, "deep_review", done.prompt_version, done.turns, trace)
    if not done.turns and done.stopped:
        raise HTTPException(502, f"The review could not run ({done.stopped}).")
    return {
        "version": project.version,
        "text": done.text,
        "unsupported": done.unsupported,
        "stopped": done.stopped,
        "cost_usd": str(done.cost_usd),
    }


# -- operations view


def _operators() -> set[str]:
    raw = os.environ.get("CLOUDFORGE_OPERATORS", "")
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def _latest_evals() -> dict[str, Any] | None:
    folder = ROOT / "evals" / "results"
    runs = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []
    # The golden interviews; adversarial and research runs are in the history.
    runs = [r for r in runs if not r.name.startswith(("adversarial_", "research_"))]
    if not runs:
        return None
    report = json.loads(runs[-1].read_text(encoding="utf-8"))
    return {
        "model": report.get("model"),
        "prompt_version": report.get("prompt_version"),
        "at": report.get("at"),
        "passed": report.get("passed", 0),
        "total": report.get("total", 0),
        "target": report.get("target", report.get("total", 0)),
        "judge_average": report.get("judge_average"),
    }


def _eval_history() -> list[dict[str, Any]]:
    """Every recorded eval run, oldest first, so the pass rate can be read over time."""
    path = ROOT / "evals" / "results" / "history.jsonl"
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()][-200:]


@router.get("/ops/metrics")
def metrics(user: CurrentUser, store: StoreDep, days: int = 7) -> dict[str, Any]:
    """Model use across every project. Only people listed in CLOUDFORGE_OPERATORS may read it."""
    if user.email.lower() not in _operators():
        raise HTTPException(403, "only operators can see model metrics")
    days = max(1, min(days, 90))
    since = (datetime.now(UTC) - timedelta(days=days)).isoformat()
    return {"days": days} | summarise(store.calls_since(since), _latest_evals(), _eval_history())
