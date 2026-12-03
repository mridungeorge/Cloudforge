"""Zip export of validated bundles only. Covers FR-17 (the zip half) and the NFR-05 job metric."""

import io
import json
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cloudforge import export_api
from cloudforge.generate.pipeline import SandboxError, StepResult
from cloudforge.main import app
from cloudforge.projects import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient

GOLDEN = Path(__file__).parent / "golden"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    store = Store(tmp_path / "export.db")
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app)
    app.dependency_overrides.clear()


def project(client: TestClient, name: str = "serverless_api") -> str:
    ir = json.loads((GOLDEN / f"{name}.json").read_text("utf-8"))
    return str(client.post("/v1/projects", json={"name": "p", "ir": ir}).json()["id"])


def finished(client: TestClient, job: str) -> dict[str, Any]:
    for _ in range(200):
        body: dict[str, Any] = client.get(f"/v1/exports/{job}").json()
        if body["status"] != "running":
            return body
        time.sleep(0.02)
    raise AssertionError("the job did not finish")


def pipeline(*steps: tuple[str, int]) -> Any:
    return lambda files, root, out=None: [StepResult(name, code, "log") for name, code in steps]


def test_a_validated_bundle_can_be_downloaded(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_api, "run_pipeline", pipeline(("fmt", 0), ("checkov", 0)))
    pid = project(client)
    started = client.post(f"/v1/projects/{pid}/export")
    assert started.status_code == 202
    job = started.json()["id"]
    done = finished(client, job)
    assert done["status"] == "passed"
    assert done["seconds"] is not None and done["seconds"] < 240  # NFR-05 metric is recorded
    download = client.get(f"/v1/exports/{job}/download")
    assert download.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(download.content)).namelist()
    assert any(n.endswith("main.tf") for n in names)
    report = zipfile.ZipFile(io.BytesIO(download.content)).read("VALIDATION.txt").decode()
    assert "version 1" in report and "checkov: passed" in report


def test_a_failed_pipeline_gives_no_files(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_api, "run_pipeline", pipeline(("fmt", 0), ("checkov", 1)))
    job = client.post(f"/v1/projects/{project(client)}/export").json()["id"]
    body = finished(client, job)
    assert body["status"] == "failed"
    assert [s["name"] for s in body["steps"] if not s["passed"]] == ["checkov"]
    assert client.get(f"/v1/exports/{job}/download").status_code == 409


def test_an_empty_pipeline_result_is_not_a_pass(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_api, "run_pipeline", pipeline())
    job = client.post(f"/v1/projects/{project(client)}/export").json()["id"]
    assert finished(client, job)["status"] == "failed"


def test_sandbox_problems_are_reported(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(files: Any, root: Any, out: Any = None) -> Any:
        raise SandboxError("docker is not running")

    monkeypatch.setattr(export_api, "run_pipeline", broken)
    job = client.post(f"/v1/projects/{project(client)}/export").json()["id"]
    body = finished(client, job)
    assert body["status"] == "failed" and "docker" in body["message"]


def test_a_design_that_cannot_be_generated_is_refused(client: TestClient) -> None:
    pid = client.post("/v1/projects", json={"name": "empty"}).json()["id"]
    response = client.post(f"/v1/projects/{pid}/export")
    assert response.status_code == 422
    assert client.post("/v1/projects/nope/export").status_code == 404
    assert client.get("/v1/exports/nope").status_code == 404


def test_an_azure_bundle_is_generated_and_named_for_its_cloud(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, str] = {}

    def run(files: dict[str, str], root: Any, out: Any = None) -> list[StepResult]:
        seen.update(files)
        return [StepResult("fmt", 0, "")]

    monkeypatch.setattr(export_api, "run_pipeline", run)
    started = client.post(f"/v1/projects/{project(client)}/export?cloud=azure")
    assert started.json()["cloud"] == "azure"
    job = started.json()["id"]
    assert finished(client, job)["status"] == "passed"
    assert any("azurerm" in text for text in seen.values())
    download = client.get(f"/v1/exports/{job}/download")
    assert "cloudforge-azure.zip" in download.headers["content-disposition"]


def test_a_google_bundle_can_be_exported(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, str] = {}

    def run(files: dict[str, str], root: Any, out: Any = None) -> list[StepResult]:
        seen.update(files)
        return [StepResult("fmt", 0, "")]

    monkeypatch.setattr(export_api, "run_pipeline", run)
    started = client.post(f"/v1/projects/{project(client)}/export?cloud=gcp")
    assert started.json()["cloud"] == "gcp"
    assert finished(client, started.json()["id"])["status"] == "passed"
    assert any('provider "google"' in text for text in seen.values())


@pytest.mark.parametrize("code", [0, 1])
def test_rendered_diagrams_join_the_zip_only_when_every_step_passed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    def run(files: dict[str, str], root: Any, out: dict[str, str]) -> list[StepResult]:
        out["blueprint/diagrams/architecture.html"] = "<html>rendered</html>"
        out["elsewhere.txt"] = "not part of the blueprint"
        return [StepResult("blueprint-diagrams", code, "")]

    monkeypatch.setattr(export_api, "run_pipeline", run)
    job = client.post(f"/v1/projects/{project(client)}/export").json()["id"]
    assert finished(client, job)["status"] == ("passed" if code == 0 else "failed")
    download = client.get(f"/v1/exports/{job}/download")
    if code:
        assert download.status_code != 200
        return
    names = zipfile.ZipFile(io.BytesIO(download.content)).namelist()
    assert "blueprint/diagrams/architecture.html" in names
    assert "blueprint/README.md" in names and "elsewhere.txt" not in names


def test_an_unknown_cloud_is_refused(client: TestClient) -> None:
    response = client.post(f"/v1/projects/{project(client)}/export?cloud=oracle")
    assert response.status_code == 422


def test_an_older_stamp_gives_upgrade_notes(client: TestClient) -> None:
    """FR-20: a regenerated bundle shows its version diff."""
    pid = project(client)
    older = {"catalog_version": "0.15.0", "cloud": "aws", "files": {"infra/old.tf": "0" * 64}}
    found = client.post(f"/v1/projects/{pid}/bundle/diff?cloud=aws", json=older).json()
    assert found["from_version"] == "0.15.0"
    assert found["notes"][0]["version"] == "0.16.0"
    assert found["removed"] == ["infra/old.tf"] and found["added"]
    assert "# Upgrade from catalog 0.15.0" in found["markdown"]
    bad = client.post(f"/v1/projects/{pid}/bundle/diff", json={"hello": 1})
    assert bad.status_code == 422


def test_a_failure_names_the_nodes_it_points_at(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(files: dict[str, str], root: Path, out: Any = None) -> list[StepResult]:
        return [StepResult("checkov", 1, 'Check failed for aws_sqs_queue.this["jobs"]')]

    monkeypatch.setattr(export_api, "run_pipeline", failing)
    job = client.post(f"/v1/projects/{project(client)}/export").json()["id"]
    body = finished(client, job)
    assert body["steps"][0]["node_ids"] == ["jobs"]
