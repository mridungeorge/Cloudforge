"""Zip export. Files leave only after every pipeline step passed on exactly those files.

Jobs live in memory, so a restart forgets them; the jobs table arrives with sign-in (phase 7).
"""

import io
import json
import logging
import threading
import time
import uuid
import zipfile
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from cloudforge import priorities, ratelimit, team_api
from cloudforge.agent.api import NO_CREDENTIALS, LLMDep
from cloudforge.assist import call_row, sections
from cloudforge.auth import EDITOR, VIEWER, CurrentUser, check_role
from cloudforge.blueprint import delta
from cloudforge.blueprint.document import Section
from cloudforge.catalog.loader import Catalog
from cloudforge.deps import ROOT, CatalogDep
from cloudforge.engines_api import outlook
from cloudforge.generate.bundle import build
from cloudforge.generate.common import GenerationError
from cloudforge.generate.pipeline import SandboxError, run_pipeline
from cloudforge.generate.preview import failed_nodes
from cloudforge.generate.stamp import STAMP, compare, load_upgrades, upgrade_notes
from cloudforge.ir.models import ArchitectureIR
from cloudforge.lab_evidence import Attached, Evidence
from cloudforge.pricing.crosscheck import crosscheck
from cloudforge.projects import StoreDep
from cloudforge.store import NotFound

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1")
Cloud = Literal["aws", "azure", "gcp"]
MAX_RUNNING = 2
KEPT = 20


class Step(BaseModel):
    name: str
    passed: bool
    output: str
    node_ids: list[str] = []  # the design nodes a failure points at, where it can be traced


class ExportStatus(BaseModel):
    id: str
    version: int
    cloud: Cloud
    status: Literal["running", "passed", "failed"]
    steps: list[Step] = []
    message: str | None = None
    # How long generation and validation took (NFR-05: p95 under 4 minutes).
    seconds: float | None = None


@dataclass
class _Job:
    status: ExportStatus
    project_id: str
    files: dict[str, str] = field(default_factory=dict)
    node_ids: set[str] = field(default_factory=set)
    suppressed: list[str] = field(default_factory=list)  # check ids the design accepts
    ir: ArchitectureIR | None = None
    catalog: Catalog | None = None
    crosscheck: str = "not run: no Infracost key is configured"


_jobs: "OrderedDict[str, _Job]" = OrderedDict()
_lock = threading.Lock()


def _run(job: _Job) -> None:
    status = job.status
    started = time.monotonic()
    try:
        rendered: dict[str, str] = {}
        results = run_pipeline(job.files, ROOT, rendered)
        status.steps = [
            Step(
                name=r.name,
                passed=r.passed,
                output="" if r.passed else r.output[-4000:],
                node_ids=[] if r.passed else failed_nodes(r.output, job.files, job.node_ids),
            )
            for r in results
        ]
        passed = bool(results) and all(r.passed for r in results)
        if passed and job.ir is not None and job.catalog is not None:
            # Step 11 of brief section 12. It needs Infracost's API, so it runs only with a key.
            check = crosscheck(job.files, job.ir, job.catalog, status.cloud)
            if check is not None:
                job.crosscheck = check.output
                status.steps.append(
                    Step(name=check.name, passed=check.passed,
                         output="" if check.passed else check.output[-4000:])
                )  # fmt: skip
                passed = check.passed
        if passed:  # the rendered blueprint diagrams join the files that passed
            job.files |= {k: v for k, v in rendered.items() if k.startswith("blueprint/")}
        status.status = "passed" if passed else "failed"
    except SandboxError as error:
        status.status, status.message = "failed", str(error)
    except Exception:
        log.exception("export %s failed", status.id)
        status.status, status.message = "failed", "validation could not run; see the API log"
    finally:
        status.seconds = round(time.monotonic() - started, 1)
        log.info("export %s %s in %.1f s", status.id, status.status, status.seconds)


@router.post("/projects/{project_id}/export", status_code=202, dependencies=EDITOR)
def start_export(
    project_id: str,
    user: CurrentUser,
    store: StoreDep,
    catalog: CatalogDep,
    llm: LLMDep,
    cloud: Cloud = "aws",
    narrate: bool = False,
) -> ExportStatus:
    """``narrate`` adds a short written introduction to each blueprint section (one model call
    per section). Without it the export makes no model call at all."""
    ratelimit.check("export", user.id)
    try:
        project = store.get(project_id)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    narrator = None
    if narrate:
        if llm is None:
            raise HTTPException(503, NO_CREDENTIALS)
        budget = llm.config.budgets.per_project_month_usd
        if store.month_spend(project_id) >= budget:
            raise HTTPException(429, f"This project used its USD {budget} model budget this month.")
        trace = uuid.uuid4().hex

        def narrator(built: list[Section]) -> dict[str, str]:
            written = sections.narrate(llm, built)
            for turn in written.turns:
                store.add_llm_call(
                    project_id,
                    call_row(sections.TASK, turn, written.prompt_version, trace)
                    | {"ir_version_before": project.version, "ir_version_after": project.version},
                )
            return written.prose

    if not project.ir.nodes:
        raise HTTPException(422, "there is nothing to export yet")
    if reason := team_api.export_block(store, project_id, project.version):
        raise HTTPException(409, reason)
    ranking = list(project.ir.requirements.priorities)
    if ranking:
        found = outlook(project.ir, catalog, cloud).findings
        if stops := priorities.blockers(found, catalog, ranking):
            listed = "; ".join(f"{f.title}: {f.detail}" for f in stops[:10])
            raise HTTPException(409, f"Your ranked priorities block this export. {listed}")
    pastes = [Attached.model_validate(p) for p in store.lab_results(project_id)]
    evidence = Evidence(version=project.version, pastes=pastes) if pastes else None
    try:
        files = build(cloud, project.ir, catalog, narrator, evidence)
    except GenerationError as error:
        raise HTTPException(422, str(error)) from error
    with _lock:
        if sum(j.status.status == "running" for j in _jobs.values()) >= MAX_RUNNING:
            raise HTTPException(429, "other exports are being validated; try again shortly")
        status = ExportStatus(
            id=uuid.uuid4().hex, version=project.version, cloud=cloud, status="running"
        )
        accepted = [s.check for s in project.ir.suppressions]
        job = _Job(
            status, project_id, files, {n.id for n in project.ir.nodes}, accepted,
            project.ir, catalog,
        )  # fmt: skip
        _jobs[job.status.id] = job
        _trim()
    store.record(
        project_id, "export.created", id=status.id, version=status.version, cloud=status.cloud
    )
    response = job.status.model_copy()
    threading.Thread(target=_run, args=(job,), daemon=True).start()
    return response


def _trim() -> None:
    """Drop the oldest finished jobs past KEPT. Running jobs stay, so MAX_RUNNING counts them."""
    finished = [key for key, job in _jobs.items() if job.status.status != "running"]
    for key in finished[: max(0, len(_jobs) - KEPT)]:
        del _jobs[key]


def bundle_files(job: _Job) -> dict[str, str]:
    """What a person receives, by zip or GitHub: the files plus the validation report."""
    report = [
        f"Design version {job.status.version}. Static checks and mocked plans only;",
        "this bundle has not been applied to a cloud account.",
        "",
        *(f"{s.name}: passed" for s in job.status.steps),
        *(f"suppressed {check}" for check in job.suppressed),
        "",
        f"Cost cross-check: {job.crosscheck.splitlines()[0] if job.crosscheck else 'not run'}",
    ]
    extra = {"COST_CROSSCHECK.txt": job.crosscheck} if "\n" in job.crosscheck else {}
    return job.files | extra | {"VALIDATION.txt": "\n".join(report) + "\n"}


def _job(job_id: str) -> _Job:
    with _lock:
        if job_id not in _jobs:
            raise HTTPException(404, "no such export")
        return _jobs[job_id]


@router.get("/exports/{job_id}")
def export_status(job_id: str, user: CurrentUser, store: StoreDep) -> ExportStatus:
    job = _job(job_id)
    check_role(store, job.project_id, user, "viewer")
    return job.status


@router.get("/exports/{job_id}/download")
def download(job_id: str, user: CurrentUser, store: StoreDep) -> Response:
    job = _job(job_id)
    check_role(store, job.project_id, user, "editor")
    if job.status.status != "passed":
        raise HTTPException(409, "only a bundle that passed validation can be downloaded")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in sorted(bundle_files(job).items()):
            archive.writestr(name, text)
    store.record(job.project_id, "export.downloaded", id=job.status.id)
    return Response(
        buffer.getvalue(),
        media_type="application/zip",
        headers={
            "content-disposition": f'attachment; filename="cloudforge-{job.status.cloud}.zip"'
        },
    )


class BundleDiff(BaseModel):
    from_version: str
    to_version: str
    design_changed: bool
    added: list[str]
    removed: list[str]
    changed: list[str]
    notes: list[dict[str, Any]]
    markdown: str


@router.post("/projects/{project_id}/bundle/diff", dependencies=VIEWER)
def bundle_diff(
    project_id: str,
    older: dict[str, Any],
    store: StoreDep,
    catalog: CatalogDep,
    cloud: Cloud = "aws",
) -> BundleDiff:
    """Compare the cloudforge.json of a bundle the user already has with the bundle the current
    design would produce now (FR-20). Nothing is validated or exported."""
    try:
        project = store.get(project_id)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    try:
        current = json.loads(build(cloud, project.ir, catalog)[STAMP])
        diff = compare(older, current, load_upgrades(catalog.root))
    except GenerationError as error:
        raise HTTPException(422, str(error)) from error
    except (ValueError, TypeError, AttributeError) as error:
        raise HTTPException(422, f"that is not a usable {STAMP}: {error}") from error
    return BundleDiff(
        from_version=diff.from_version,
        to_version=diff.to_version,
        design_changed=diff.design_changed,
        added=diff.added,
        removed=diff.removed,
        changed=diff.changed,
        notes=[n.model_dump() for n in diff.notes],
        markdown=upgrade_notes(diff),
    )


class BlueprintDelta(BaseModel):
    from_version: int
    to_version: int
    cloud: Cloud
    summary: dict[str, Any]
    html: str


@router.get("/projects/{project_id}/blueprint/delta", dependencies=VIEWER)
def blueprint_delta(
    project_id: str,
    user: CurrentUser,
    store: StoreDep,
    catalog: CatalogDep,
    from_version: int,
    to_version: int | None = None,
    cloud: Cloud = "aws",
) -> BlueprintDelta:
    """Archify's delta comparison of the architecture diagram at two saved versions (brief
    section 14). ``to_version`` defaults to the current one. No model call is made."""
    ratelimit.check("export", user.id)
    try:
        head = to_version or store.get(project_id).version
        older = store.version_ir(project_id, from_version)
        newer = store.version_ir(project_id, head)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    try:
        found = delta.compare(older, newer, catalog, cloud)
    except SandboxError as error:
        raise HTTPException(503, f"the comparison could not run: {error}") from error
    return BlueprintDelta(
        from_version=from_version, to_version=head, cloud=cloud, summary=found.summary,
        html=found.html,
    )  # fmt: skip
