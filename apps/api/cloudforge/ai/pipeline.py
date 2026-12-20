"""Validate a generated AI starter project (AFR-11).

``run_ai_pipeline`` uses the toolchain sandbox, like the cloud bundles: a fresh container with no
network. ``run_locally`` runs the same script on this machine for the tests and for
``tasks.py ai-golden``; the API never uses it.
"""

import os
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

from cloudforge.generate.pipeline import StepResult, parse_steps, run_pipeline, write_files

SCRIPT = "ai_pipeline.sh"
STEPS = ["ruff", "format", "mypy", "pytest", "evals", "config", "gitleaks", "blueprint-diagrams"]


def run_ai_pipeline(
    files: Mapping[str, str], root: Path, outputs: dict[str, str] | None = None
) -> list[StepResult]:
    """With ``outputs``, the rendered blueprint diagram pages are put into it."""
    return run_pipeline(files, root, outputs, script=SCRIPT)


def run_locally(
    files: Mapping[str, str],
    root: Path,
    outputs: dict[str, str] | None = None,
    timeout: int = 600,
) -> list[StepResult]:
    with tempfile.TemporaryDirectory(prefix="cloudforge-ai-") as folder:
        write_files(files, Path(folder))
        done = subprocess.run(
            ["bash", str(root / "sandbox" / SCRIPT)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            env=os.environ | {"WORK": folder, "PYTHON": sys.executable},
        )
    return parse_steps(done.stdout)
