"""Generate, validate and download an AI starter project (AFR-11, AFR-15).

Validation runs in the toolchain sandbox. A bundle can be downloaded only after every step passed.
"""

import io
import logging
import threading
import time
import uuid
import zipfile
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from cloudforge import ratelimit, team_api
from cloudforge.ai import blueprint, pipeline
from cloudforge.ai.deps import AiCatalogDep
from cloudforge.ai.generate import GenerationError, node_files, render
from cloudforge.ai.graph import Design
from cloudforge.ai.guidance_api import stored_evals
from cloudforge.ai.lenses import load_lens
from cloudforge.ai.models import Lens
from cloudforge.ai.priorities import blockers
from cloudforge.ai.review import evaluate
from cloudforge.ai.validate import validate_ai
from cloudforge.auth import EDITOR, CurrentUser, check_role
from cloudforge.deps import ROOT
from cloudforge.generate.pipeline import SandboxError
from cloudforge.projects_store import StoreDep
from cloudforge.store import NotFound

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/ai", tags=["ai export"])
MAX_RUNNING = 2
KEPT = 20


class AiStep(BaseModel):
    name: str
    passed: bool
    output: str
    node_ids: list[str] = []


class AiExportStatus(BaseModel):
    id: str
    version: int
    lens: Lens
    status: Literal["running", "passed", "failed"]
    steps: list[AiStep] = []
    message: str | None = None
    seconds: float | None = None


@dataclass
class _Job:
    status: AiExportStatus
    project_id: str
    files: dict[str, str] = field(default_factory=dict)


_jobs: "OrderedDict[str, _Job]" = OrderedDict()
_lock = threading.Lock()


def _trim() -> None:
    """Drop the oldest finished jobs past KEPT. Running jobs stay, so MAX_RUNNING counts them."""
    finished = [key for key, job in _jobs.items() if job.status.status != "running"]
    for key in finished[: max(0, len(_jobs) - KEPT)]:
        del _jobs[key]


def failed_nodes(output: str, files: dict[str, str]) -> list[str]:
    """The design nodes whose own files a failing step names."""
    return sorted(
        node_id
        for node_id, names in node_files(files).items()
        if any(name.removeprefix("app/") in output for name in names)
    )


def _run(job: _Job) -> None:
    status = job.status
    started = time.monotonic()
    try:
        rendered: dict[str, str] = {}
        results = pipeline.run_ai_pipeline(job.files, ROOT, rendered)
        status.steps = [
            AiStep(
                name=r.name,
                passed=r.passed,
                output="" if r.passed else r.output[-4000:],
                node_ids=[] if r.passed else failed_nodes(r.output, job.files),
            )
            for r in results
        ]
        ran = {r.name for r in results}
        missing = [name for name in pipeline.STEPS if name not in ran]
        if missing:
            status.message = f"these checks did not run: {', '.join(missing)}"
        passed = bool(results) and not missing and all(r.passed for r in results)
        status.status = "passed" if passed else "failed"
        if passed:  # the rendered blueprint diagram joins the files that passed
            job.files |= {k: v for k, v in rendered.items() if k.startswith("blueprint/")}
    except SandboxError as error:
        status.status, status.message = "failed", str(error)
    except Exception:
        log.exception("AI export %s failed", status.id)
        status.status, status.message = "failed", "validation could not run; see the API log"
    finally:
        status.seconds = round(time.monotonic() - started, 1)


@router.post("/projects/{project_id}/export", status_code=202, dependencies=EDITOR)
def start_export(
    project_id: str,
    user: CurrentUser,
    store: StoreDep,
    catalog: AiCatalogDep,
    lens: Lens = "direct",
) -> AiExportStatus:
    ratelimit.check("export", user.id)
    try:
        project = store.ai_get(project_id)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    if reason := team_api.export_block(store, project_id, project.version):
        raise HTTPException(409, reason)
    if issues := validate_ai(project.ir, catalog):
        raise HTTPException(422, {"issues": [i.model_dump() for i in issues]})
    design = Design(project.ir, catalog)
    data = load_lens(catalog, lens)
    if project.ir.nodes:
        # The hard rules: nothing is generated for a design that can act unchecked.
        findings = evaluate(design, data).review.findings
        ranking = project.ir.requirements.priorities
        stops = [f for f in findings if f.lens == "safety" and f.severity == "high"]
        stops += [f for f in blockers(findings, catalog, ranking) if f not in stops]
        if stops:
            listed = "; ".join(f"{f.title}: {f.detail}" for f in stops[:10])
            raise HTTPException(
                409, f"Fix the high safety findings and your priorities' blockers first. {listed}"
            )
    try:
        evidence = stored_evals(store, project_id)
        files = render(design, data) | blueprint.generate(design, data, evidence)
    except GenerationError as error:
        raise HTTPException(422, str(error)) from error
    with _lock:
        if sum(j.status.status == "running" for j in _jobs.values()) >= MAX_RUNNING:
            raise HTTPException(429, "other exports are being validated; try again shortly")
        status = AiExportStatus(
            id=uuid.uuid4().hex, version=project.version, lens=lens, status="running"
        )
        job = _Job(status, project_id, files)
        _jobs[status.id] = job
        _trim()
    store.record(project_id, "export.created", id=status.id, version=status.version, lens=lens)
    response = status.model_copy()
    threading.Thread(target=_run, args=(job,), daemon=True).start()
    return response


def _job(job_id: str) -> _Job:
    with _lock:
        if job_id not in _jobs:
            raise HTTPException(404, "no such export")
        return _jobs[job_id]


@router.get("/exports/{job_id}")
def export_status(job_id: str, user: CurrentUser, store: StoreDep) -> AiExportStatus:
    job = _job(job_id)
    check_role(store, job.project_id, user, "viewer")
    return job.status


@router.get("/exports/{job_id}/download")
def download(job_id: str, user: CurrentUser, store: StoreDep) -> Response:
    job = _job(job_id)
    check_role(store, job.project_id, user, "editor")
    if job.status.status != "passed":
        raise HTTPException(409, "only a bundle that passed validation can be downloaded")
    report = [
        f"Design version {job.status.version}, hosting option {job.status.lens}.",
        "Checked with the stub model only: lint, types, wiring tests and an offline eval run.",
        "No model was called and answer quality was not measured.",
        "",
        *(f"{s.name}: passed" for s in job.status.steps),
    ]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in sorted(
            (job.files | {"VALIDATION.txt": "\n".join(report) + "\n"}).items()
        ):
            archive.writestr(name, text)
    store.record(job.project_id, "export.downloaded", id=job.status.id)
    return Response(
        buffer.getvalue(),
        media_type="application/zip",
        headers={
            "content-disposition": f'attachment; filename="cloudforge-ai-{job.status.lens}.zip"'
        },
    )
