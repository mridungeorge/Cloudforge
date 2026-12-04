"""Archify's delta comparison between two blueprint versions (brief section 14). Covers FR-15 and
FR-20. The sandbox test needs Docker and the toolchain image."""

import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from cloudforge.blueprint import delta
from cloudforge.catalog.loader import Catalog
from cloudforge.generate.pipeline import IMAGE
from cloudforge.ir.models import ArchitectureIR
from cloudforge.main import app
from cloudforge.projects import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient

GOLDEN = Path(__file__).resolve().parent / "golden"


def versions() -> tuple[ArchitectureIR, ArchitectureIR]:
    doc = json.loads((GOLDEN / "three_tier.json").read_text("utf-8"))
    base = ArchitectureIR.model_validate(doc)
    doc["nodes"] = [n for n in doc["nodes"] if n["id"] != "cache"]
    doc["edges"] = [e for e in doc["edges"] if "cache" not in (e.get("from"), e.get("to"))]
    return base, ArchitectureIR.model_validate(doc)


def test_both_versions_use_the_blueprint_converter(catalog: Catalog) -> None:
    base, head = versions()
    files = delta.inputs(base, head, catalog, "aws")
    ids = {name: {c["id"] for c in json.loads(text)["components"]} for name, text in files.items()}
    assert "cache" in ids["base.json"] and "cache" not in ids["head.json"]


def _sandbox() -> bool:
    if not shutil.which("docker"):
        return False
    found = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, check=False)
    return found.returncode == 0


@pytest.mark.skipif(
    not _sandbox() and not os.environ.get("CLOUDFORGE_REQUIRE_SANDBOX"),
    reason="needs Docker and the sandbox image",
)
def test_archify_reports_the_removed_component(catalog: Catalog) -> None:
    base, head = versions()
    found = delta.compare(base, head, catalog, "aws")
    assert found.summary["ok"] is True
    assert found.summary["summary"]["components"]["removed"] == 1
    assert found.html.lstrip().lower().startswith("<!doctype html")


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    saved = Store(tmp_path / "delta.db")
    app.dependency_overrides[get_store] = lambda: saved
    yield saved
    app.dependency_overrides.pop(get_store, None)


def test_the_endpoint_compares_two_saved_versions(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    base, head = versions()
    client = TestClient(app)
    created = client.post(
        "/v1/projects", json={"name": "delta", "ir": base.model_dump(mode="json", by_alias=True)}
    )
    project_id = created.json()["id"]
    store.append(project_id, 1, head)
    seen: list[tuple[int, int]] = []

    def fake(older: ArchitectureIR, newer: ArchitectureIR, *_: object) -> delta.Delta:
        seen.append((len(older.nodes), len(newer.nodes)))
        return delta.Delta({"ok": True}, "<!doctype html>")

    monkeypatch.setattr(delta, "compare", fake)
    answer = client.get(f"/v1/projects/{project_id}/blueprint/delta?from_version=1")
    assert answer.status_code == 200, answer.text
    assert answer.json()["to_version"] == 2
    assert seen == [(len(base.nodes), len(head.nodes))]
    missing = client.get(f"/v1/projects/{project_id}/blueprint/delta?from_version=9")
    assert missing.status_code == 404
