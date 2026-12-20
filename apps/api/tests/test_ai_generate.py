"""The generated starter project, its validation and its export (AFR-11)."""

import io
import json
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from cloudforge.ai.catalog import AiCatalog, load_ai_catalog
from cloudforge.ai.generate import GenerationError, node_files, render
from cloudforge.ai.graph import Design
from cloudforge.ai.lenses import load_lens
from cloudforge.ai.models import LENSES, AiIR
from cloudforge.ai.ops import apply_ai_ops
from cloudforge.ai.patterns import ai_pattern_ops, load_ai_patterns
from cloudforge.ai.pipeline import run_locally
from cloudforge.ai.projects_api import blank
from cloudforge.main import app
from cloudforge.projects_store import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient

from .conftest import ROOT, read_fixture

GOLDEN = ["rag_chatbot", "tool_assistant", "batch_classifier"]


@pytest.fixture(scope="module")
def ai_catalog() -> AiCatalog:
    return load_ai_catalog(ROOT / "packages" / "catalog")


def golden(name: str, catalog: AiCatalog, lens: str = "direct") -> dict[str, str]:
    ir = AiIR.model_validate(read_fixture(f"ai/{name}.json"))
    return render(Design(ir, catalog), load_lens(catalog, lens))  # type: ignore[arg-type]


def from_pattern(pattern_id: str, catalog: AiCatalog) -> dict[str, str]:
    ir = apply_ai_ops(blank("x"), ai_pattern_ops(blank("x"), catalog, pattern_id), catalog)
    return render(Design(ir, catalog), load_lens(catalog, "direct"))


def test_rendering_is_deterministic_and_has_the_agreed_layout(ai_catalog: AiCatalog) -> None:
    files = golden("rag_chatbot", ai_catalog)
    assert files == golden("rag_chatbot", ai_catalog)
    for name in (
        "app/README.md",
        "app/pyproject.toml",
        "app/config/models.yaml",
        "app/config/design.json",
        "app/prompts/answer.md",
        "app/guardrails/screen.yaml",
        "app/guardrails/check.yaml",
        "app/evals/evals/cases.jsonl",
        "app/evals/run.py",
        "app/src/app/pipeline.py",
        "app/tests/test_wiring.py",
        "app/lab/docker-compose.yaml",
        "app/.github/workflows/ci.yml",
    ):
        assert name in files, name
    assert node_files(files)["answer"] == ["app/prompts/answer.md"]


def test_model_ids_live_only_in_the_models_file(ai_catalog: AiCatalog) -> None:
    for lens in LENSES:
        files = golden("rag_chatbot", ai_catalog, lens)
        models = yaml.safe_load(files["app/config/models.yaml"])
        assert models["lens"] == lens
        model_id = models["models"][0]["model"]
        assert model_id and "claude-sonnet-5-5" in model_id
        others = {k: v for k, v in files.items() if k not in ("app/config/models.yaml",)}
        assert not any(model_id in text for text in others.values())


def test_limits_come_from_node_props(ai_catalog: AiCatalog) -> None:
    document = read_fixture("ai/tool_assistant.json")
    agent = next(n for n in document["nodes"] if n["id"] == "agent")
    agent["props"]["max_steps"] = 7
    files = render(
        Design(AiIR.model_validate(document), ai_catalog), load_lens(ai_catalog, "direct")
    )
    design = json.loads(files["app/config/design.json"])
    assert next(n for n in design["nodes"] if n["id"] == "agent")["props"]["max_steps"] == 7
    assert "max_steps: int = " not in files["app/src/app/pipeline.py"]


def test_user_text_never_lands_in_a_code_file(ai_catalog: AiCatalog) -> None:
    document: dict[str, Any] = read_fixture("ai/rag_chatbot.json")
    marker = 'x"; import os; os.system("id") #'
    document["project"]["name"] = marker
    for node in document["nodes"]:
        node["name"] = marker
    files = render(
        Design(AiIR.model_validate(document), ai_catalog), load_lens(ai_catalog, "direct")
    )
    for name, text in files.items():
        if name.endswith(".py"):
            assert "os.system" not in text, name
    assert json.loads(files["app/config/design.json"])["name"] == marker
    assert 'name = "x-import-os-os-system-id"' in files["app/pyproject.toml"]


def test_no_secret_shaped_text_is_generated(ai_catalog: AiCatalog) -> None:
    for text in golden("tool_assistant", ai_catalog).values():
        assert "sk-ant-" not in text and "AKIA" not in text and "BEGIN PRIVATE KEY" not in text


def test_an_empty_design_is_refused(ai_catalog: AiCatalog) -> None:
    with pytest.raises(GenerationError):
        render(Design(blank("x"), ai_catalog), load_lens(ai_catalog, "direct"))


@pytest.mark.parametrize("name", GOLDEN)
def test_a_golden_design_passes_the_whole_validation_pipeline(
    name: str, ai_catalog: AiCatalog
) -> None:
    steps = run_locally(golden(name, ai_catalog), ROOT)
    assert [s.name for s in steps][:6] == ["ruff", "format", "mypy", "pytest", "evals", "config"]
    for step in steps:
        assert step.passed, f"{name} {step.name}:\n{step.output[-3000:]}"


@pytest.mark.parametrize(
    "pattern_id", sorted(set(load_ai_patterns(ROOT / "packages" / "catalog" / "ai")) - set(GOLDEN))
)
def test_every_other_pattern_generates_a_project_that_passes(
    pattern_id: str, ai_catalog: AiCatalog
) -> None:
    for step in run_locally(from_pattern(pattern_id, ai_catalog), ROOT):
        assert step.passed, f"{pattern_id} {step.name}:\n{step.output[-3000:]}"


# -- export routes


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    made = Store(tmp_path / "export.db")
    app.dependency_overrides[get_store] = lambda: made
    yield TestClient(app)
    app.dependency_overrides.clear()


def wait(client: TestClient, job_id: str) -> dict[str, Any]:
    for _ in range(600):
        status: dict[str, Any] = client.get(f"/v1/ai/exports/{job_id}").json()
        if status["status"] != "running":
            return status
        time.sleep(0.2)
    raise AssertionError("the export did not finish")


def test_export_is_refused_without_every_check_then_downloads_when_all_pass(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = {"name": "p", "ir": read_fixture("ai/rag_chatbot.json")}
    pid = client.post("/v1/ai/projects", json=body).json()["id"]
    # The sandbox is replaced by the same script run locally, which has no Gitleaks.
    monkeypatch.setattr("cloudforge.ai.pipeline.run_ai_pipeline", run_locally)
    started = client.post(f"/v1/ai/projects/{pid}/export?lens=aws")
    assert started.status_code == 202, started.text
    status = wait(client, started.json()["id"])
    if status["status"] == "failed":  # no secrets scanner on this machine: export stays shut
        assert status["message"].startswith("these checks did not run: gitleaks")
        assert all(s["passed"] for s in status["steps"])
        assert client.get(f"/v1/ai/exports/{status['id']}/download").status_code == 409
        monkeypatch.setattr("cloudforge.ai.pipeline.STEPS", [s["name"] for s in status["steps"]])
        status = wait(client, client.post(f"/v1/ai/projects/{pid}/export?lens=aws").json()["id"])
    assert status["status"] == "passed", status
    got = client.get(f"/v1/ai/exports/{status['id']}/download")
    assert got.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(got.content)).namelist()
    assert "app/config/models.yaml" in names and "VALIDATION.txt" in names
    assert "blueprint/README.md" in names and "blueprint/diagrams/architecture.json" in names


def test_a_failing_step_closes_the_export_and_names_the_node(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cloudforge.generate.pipeline import StepResult

    def broken(files: dict[str, str], root: Path, outputs: Any = None) -> list[StepResult]:
        return [StepResult("config", 1, "tools/lookup.json: the tool schema is not strict")]

    body = {"name": "p", "ir": read_fixture("ai/tool_assistant.json")}
    pid = client.post("/v1/ai/projects", json=body).json()["id"]
    monkeypatch.setattr("cloudforge.ai.pipeline.run_ai_pipeline", broken)
    status = wait(client, client.post(f"/v1/ai/projects/{pid}/export").json()["id"])
    assert status["status"] == "failed"
    assert status["steps"][0]["node_ids"] == ["lookup"]
    assert client.get(f"/v1/ai/exports/{status['id']}/download").status_code == 409


def test_export_is_blocked_by_a_high_safety_finding(client: TestClient) -> None:
    body = {"name": "p", "ir": read_fixture("ai/batch_classifier.json")}
    pid = client.post("/v1/ai/projects", json=body).json()["id"]
    refused = client.post(f"/v1/ai/projects/{pid}/export")
    assert refused.status_code == 409 and "safety" in refused.json()["detail"]
    empty = client.post("/v1/ai/projects", json={"name": "e"}).json()["id"]
    assert client.post(f"/v1/ai/projects/{empty}/export").status_code == 422
