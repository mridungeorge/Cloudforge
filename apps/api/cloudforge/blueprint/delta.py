"""What changed between two blueprint versions, drawn by Archify's delta comparison (brief
section 14). Covers FR-15 and FR-20.

Both versions go through the same architecture converter as the blueprint, then
`archify compare architecture` runs in the toolchain sandbox, with the same limits as a
validation job and no network. It returns a summary and a self-contained HTML page.
"""

import json
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cloudforge.blueprint.archify import architecture
from cloudforge.catalog.loader import Catalog
from cloudforge.generate.pipeline import IMAGE, SandboxError
from cloudforge.ir.models import ArchitectureIR

TIMEOUT_SECONDS = 120
_SCRIPT = (
    "cd /tmp && node /opt/archify/bin/archify.mjs compare architecture "
    "/in/base.json /in/head.json /tmp/delta.html --json > /tmp/summary.json "
    "&& cp /tmp/delta.html /tmp/summary.json /out/"
)


@dataclass(frozen=True)
class Delta:
    summary: dict[str, Any]
    html: str


def inputs(
    base: ArchitectureIR, head: ArchitectureIR, catalog: Catalog, cloud: str
) -> dict[str, str]:
    """The two architecture diagrams Archify compares, keyed by file name."""
    return {
        "base.json": json.dumps(architecture(base, catalog, cloud), indent=2),
        "head.json": json.dumps(architecture(head, catalog, cloud), indent=2),
    }


def compare(base: ArchitectureIR, head: ArchitectureIR, catalog: Catalog, cloud: str) -> Delta:
    container = f"cloudforge-delta-{uuid.uuid4().hex[:12]}"
    with tempfile.TemporaryDirectory(prefix="cloudforge-delta-") as folder:
        given, out = Path(folder) / "in", Path(folder) / "out"
        given.mkdir()
        out.mkdir()
        for name, text in inputs(base, head, catalog, cloud).items():
            (given / name).write_text(text, encoding="utf-8")
        given.chmod(0o755)
        out.chmod(0o777)  # written by the sandbox user
        command = [
            "docker", "run", "--rm", "--name", container,
            "--network", "none", "--read-only", "--tmpfs", "/tmp:exec,size=512m",
            "--memory", "1g", "--cpus", "1", "--pids-limit", "256",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "-v", f"{given}:/in:ro", "-v", f"{out}:/out:rw",
            IMAGE, "bash", "-c", _SCRIPT,
        ]  # fmt: skip
        try:
            done = subprocess.run(
                command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=TIMEOUT_SECONDS, check=False,
            )  # fmt: skip
        except subprocess.TimeoutExpired as error:
            subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)
            raise SandboxError(f"the comparison took longer than {TIMEOUT_SECONDS}s") from error
        page, summary = out / "delta.html", out / "summary.json"
        if done.returncode or not page.is_file() or not summary.is_file():
            raise SandboxError(done.stderr.strip()[-2000:] or "Archify could not compare them")
        return Delta(json.loads(summary.read_text("utf-8")), page.read_text("utf-8"))
