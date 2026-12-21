"""Pinned dependencies and the release workflow (brief section 19). Covers NFR-17."""

import re
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]


def test_every_python_dependency_is_pinned() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    wanted = list(project["dependencies"])
    for group in project["optional-dependencies"].values():
        wanted += group
    loose = [d for d in wanted if not re.fullmatch(r"[A-Za-z0-9_.\-\[\],]+==[\w.]+", d)]
    assert loose == []


def test_the_web_app_has_a_lockfile() -> None:
    assert (ROOT / "apps" / "web" / "pnpm-lock.yaml").is_file()


def test_releases_get_an_sbom_and_a_signed_sandbox_image() -> None:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text("utf-8"))
    steps = [s for job in workflow["jobs"].values() for s in job["steps"]]
    uses = " ".join(str(s.get("uses", "")) for s in steps)
    runs = " ".join(str(s.get("run", "")) for s in steps)
    assert "sbom-action" in uses
    assert "cosign sign" in runs and "cosign verify" in runs
    assert workflow["permissions"]["id-token"] == "write"  # keyless signing, no stored key
