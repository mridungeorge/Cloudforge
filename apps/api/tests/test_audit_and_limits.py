"""Append-only audit log and rate limits (brief section 12). Covers FR-19 (the audit log half).

Members and roles need sign-in and are not covered here.
"""

import json
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cloudforge import export_api, ratelimit
from cloudforge.generate.pipeline import StepResult
from cloudforge.main import app
from cloudforge.projects import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient

GOLDEN = Path(__file__).parent / "golden"


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "audit.db")


@pytest.fixture
def client(store: Store) -> Iterator[TestClient]:
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app)
    app.dependency_overrides.clear()


def project(client: TestClient) -> str:
    ir = json.loads((GOLDEN / "serverless_api.json").read_text("utf-8"))
    return str(client.post("/v1/projects", json={"name": "p", "ir": ir}).json()["id"])


def actions(client: TestClient, project_id: str) -> list[str]:
    return [e["action"] for e in client.get(f"/v1/projects/{project_id}/audit").json()]


def export(client: TestClient, project_id: str) -> str:
    job = str(client.post(f"/v1/projects/{project_id}/export").json()["id"])
    for _ in range(200):
        if client.get(f"/v1/exports/{job}").json()["status"] != "running":
            return job
        time.sleep(0.02)
    raise AssertionError("the job did not finish")


def passing(files: dict[str, str], root: Any, out: Any = None) -> list[StepResult]:
    return [StepResult("fmt", 0, "")]


def test_every_design_change_and_export_is_recorded(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_api, "run_pipeline", passing)
    pid = project(client)
    op = {"op": "remove_node", "id": "backups"}
    assert client.post(f"/v1/projects/{pid}/ops", json={"base_version": 1, "ops": [op]}).is_success
    client.post(f"/v1/projects/{pid}/undo")
    client.post(f"/v1/projects/{pid}/redo")
    job = export(client, pid)
    client.get(f"/v1/exports/{job}/download")
    assert actions(client, pid) == [
        "project.created",
        "ir_version.created",
        "ir_version.undone",
        "ir_version.redone",
        "export.created",
        "export.downloaded",
    ]
    entry = client.get(f"/v1/projects/{pid}/audit").json()[-2]
    assert entry["detail"] == {"id": job, "version": 2, "cloud": "aws"}


def test_a_refused_or_empty_change_is_not_recorded(client: TestClient) -> None:
    pid = project(client)
    stale = {"base_version": 9, "ops": [{"op": "remove_node", "id": "backups"}]}
    assert client.post(f"/v1/projects/{pid}/ops", json=stale).status_code == 409
    client.post(f"/v1/projects/{pid}/redo")  # nothing to redo
    assert actions(client, pid) == ["project.created"]


@pytest.mark.parametrize(
    "statement", ["update audit_log set action = 'x'", "delete from audit_log"]
)
def test_the_log_cannot_be_rewritten(client: TestClient, store: Store, statement: str) -> None:
    project(client)
    db = sqlite3.connect(store.path)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute(statement)
    db.close()


def test_an_unknown_project_has_no_log(client: TestClient) -> None:
    assert client.get("/v1/projects/nope/audit").status_code == 404


def test_generation_is_rate_limited(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export_api, "run_pipeline", passing)
    monkeypatch.setenv("CLOUDFORGE_EXPORTS_PER_HOUR", "2")
    pid = project(client)
    export(client, pid)
    export(client, pid)
    refused = client.post(f"/v1/projects/{pid}/export")
    assert refused.status_code == 429
    assert 0 < int(refused.headers["retry-after"]) <= 3600


def test_the_window_slides() -> None:
    limiter = ratelimit.Limiter()
    assert limiter.wait("a", limit=2, window=60, now=0) == 0
    assert limiter.wait("a", limit=2, window=60, now=30) == 0
    assert limiter.wait("a", limit=2, window=60, now=40) == 20  # until the first one ages out
    assert limiter.wait("b", limit=2, window=60, now=40) == 0  # others are unaffected
    assert limiter.wait("a", limit=2, window=60, now=61) == 0


def test_a_costly_request_counts_as_many() -> None:
    limiter = ratelimit.Limiter()
    assert limiter.wait("a", limit=10, window=60, now=0, cost=4) == 0
    assert limiter.wait("a", limit=10, window=60, now=10, cost=4) == 0
    # 8 used: a third costs 12, so it waits until the first four leave the window.
    assert limiter.wait("a", limit=10, window=60, now=20, cost=4) == 40
    assert limiter.wait("a", limit=10, window=60, now=20, cost=2) == 0  # a cheaper one fits
    assert limiter.wait("a", limit=10, window=60, now=20, cost=11) == 60  # more than the limit


def test_suggestions_are_charged_as_heavy_engine_runs(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLOUDFORGE_ENGINE_RUNS_PER_HOUR", str(ratelimit.HEAVY * 2))
    ir = json.loads((Path(__file__).parent / "golden" / "three_tier.json").read_text("utf-8"))
    assert client.post("/v1/engines/suggestions", json=ir).status_code == 200
    assert client.post("/v1/engines/suggestions", json=ir).status_code == 200
    assert client.post("/v1/engines/evaluate", json=ir).status_code == 429


def test_design_edits_and_new_designs_are_limited(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLOUDFORGE_NEW_DESIGNS_PER_HOUR", "1")
    monkeypatch.setenv("CLOUDFORGE_EDITS_PER_HOUR", "1")
    pid = project(client)
    assert client.post("/v1/projects", json={"name": "second"}).status_code == 429
    assert client.post(f"/v1/projects/{pid}/undo").status_code in (200, 409)
    assert client.post(f"/v1/projects/{pid}/redo").status_code == 429


def test_an_impossible_version_number_is_not_found(client: TestClient) -> None:
    pid = project(client)
    huge = 10**30
    layout = client.put(f"/v1/projects/{pid}/versions/{huge}/layout", json={})
    assert layout.status_code == 404
    delta = client.get(f"/v1/projects/{pid}/blueprint/delta?from_version={huge}")
    assert delta.status_code in (404, 422)
