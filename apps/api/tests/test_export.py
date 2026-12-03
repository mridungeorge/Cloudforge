"""Zip export of validated bundles only. Covers FR-17 (the zip half)."""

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
    return lambda files, root: [StepResult(name, code, "log") for name, code in steps]


def test_a_validated_bundle_can_be_downloaded(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_api, "run_pipeline", pipeline(("fmt", 0), ("checkov", 0)))
    pid = project(client)
    started = client.post(f"/v1/projects/{pid}/export")
    assert started.status_code == 202
    job = started.json()["id"]
    assert finished(client, job)["status"] == "passed"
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
    def broken(files: Any, root: Any) -> Any:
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

    def run(files: dict[str, str], root: Any) -> list[StepResult]:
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

    def run(files: dict[str, str], root: Any) -> list[StepResult]:
        seen.update(files)
        return [StepResult("fmt", 0, "")]

    monkeypatch.setattr(export_api, "run_pipeline", run)
    started = client.post(f"/v1/projects/{project(client)}/export?cloud=gcp")
    assert started.json()["cloud"] == "gcp"
    assert finished(client, started.json()["id"])["status"] == "passed"
    assert any('provider "google"' in text for text in seen.values())


def test_an_unknown_cloud_is_refused(client: TestClient) -> None:
    response = client.post(f"/v1/projects/{project(client)}/export?cloud=oracle")
    assert response.status_code == 422
