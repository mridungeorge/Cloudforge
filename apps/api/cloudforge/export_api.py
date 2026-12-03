"""Zip export. Files leave only after every pipeline step passed on exactly those files.

Jobs live in memory, so a restart forgets them; the jobs table arrives with sign-in (phase 7).
"""

import io
import logging
import threading
import uuid
import zipfile
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from cloudforge.deps import ROOT, CatalogDep
from cloudforge.generate import aws, azure, gcp
from cloudforge.generate.common import GenerationError
from cloudforge.generate.pipeline import SandboxError, run_pipeline
from cloudforge.projects import StoreDep
from cloudforge.store import NotFound

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1")
# Export covers more clouds than pricing: Google Cloud has Terraform but no prices yet.
Cloud = Literal["aws", "azure", "gcp"]
MAX_RUNNING = 2
KEPT = 20
GENERATORS = {"aws": aws.generate, "azure": azure.generate, "gcp": gcp.generate}


class Step(BaseModel):
    name: str
    passed: bool
    output: str


class ExportStatus(BaseModel):
    id: str
    version: int
    cloud: Cloud
    status: Literal["running", "passed", "failed"]
    steps: list[Step] = []
    message: str | None = None


@dataclass
class _Job:
    status: ExportStatus
    files: dict[str, str] = field(default_factory=dict)


_jobs: "OrderedDict[str, _Job]" = OrderedDict()
_lock = threading.Lock()


def _run(job: _Job) -> None:
    status = job.status
    try:
        results = run_pipeline(job.files, ROOT)
        status.steps = [
            Step(name=r.name, passed=r.passed, output="" if r.passed else r.output[-4000:])
            for r in results
        ]
        passed = bool(results) and all(r.passed for r in results)
        status.status = "passed" if passed else "failed"
    except SandboxError as error:
        status.status, status.message = "failed", str(error)
    except Exception:
        log.exception("export %s failed", status.id)
        status.status, status.message = "failed", "validation could not run; see the API log"


@router.post("/projects/{project_id}/export", status_code=202)
def start_export(
    project_id: str, store: StoreDep, catalog: CatalogDep, cloud: Cloud = "aws"
) -> ExportStatus:
    try:
        project = store.get(project_id)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    if not project.ir.nodes:
        raise HTTPException(422, "there is nothing to export yet")
    try:
        files = GENERATORS[cloud](project.ir, catalog)
    except GenerationError as error:
        raise HTTPException(422, str(error)) from error
    with _lock:
        if sum(j.status.status == "running" for j in _jobs.values()) >= MAX_RUNNING:
            raise HTTPException(429, "other exports are being validated; try again shortly")
        status = ExportStatus(
            id=uuid.uuid4().hex, version=project.version, cloud=cloud, status="running"
        )
        job = _Job(status, files)
        _jobs[job.status.id] = job
        while len(_jobs) > KEPT:
            _jobs.popitem(last=False)
    response = job.status.model_copy()
    threading.Thread(target=_run, args=(job,), daemon=True).start()
    return response


def _job(job_id: str) -> _Job:
    with _lock:
        if job_id not in _jobs:
            raise HTTPException(404, "no such export")
        return _jobs[job_id]


@router.get("/exports/{job_id}")
def export_status(job_id: str) -> ExportStatus:
    return _job(job_id).status


@router.get("/exports/{job_id}/download")
def download(job_id: str) -> Response:
    job = _job(job_id)
    if job.status.status != "passed":
        raise HTTPException(409, "only a bundle that passed validation can be downloaded")
    report = [
        f"Design version {job.status.version}. Static checks and mocked plans only;",
        "this bundle has not been applied to a cloud account.",
        "",
        *(f"{s.name}: passed" for s in job.status.steps),
    ]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in sorted(job.files.items()):
            archive.writestr(name, text)
        archive.writestr("VALIDATION.txt", "\n".join(report) + "\n")
    return Response(
        buffer.getvalue(),
        media_type="application/zip",
        headers={
            "content-disposition": f'attachment; filename="cloudforge-{job.status.cloud}.zip"'
        },
    )
