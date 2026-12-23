"""The sandbox runner's docker command (NFR-05), checked without Docker.

When the API runs in a container and starts the sandbox through the host's Docker, bind mounts
are resolved on the host. Everything the sandbox mounts must therefore sit inside the job's own
temporary folder, so one folder shared at the same path (TMPDIR) is all the host needs.
"""

import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest
from cloudforge.generate import pipeline

from .conftest import ROOT


def split_mount(mount: str) -> tuple[str, str]:
    """`source:/target[:ro]` -> (source, /target); the source may start with a Windows drive."""
    source, _, rest = mount.rpartition(":/")
    return source, "/" + rest.split(":")[0]


def fake_docker(seen: dict[str, Any]) -> Any:
    def run(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        mounts = [command[i + 1] for i, part in enumerate(command) if part == "-v"]
        seen["mounts"] = mounts
        seen["files"] = {
            split_mount(mount)[1]: Path(split_mount(mount)[0]).exists() for mount in mounts
        }
        seen["script"] = Path(split_mount(mounts[1])[0]).read_text(encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "@@step fmt\nok\n@@exit 0\n", "")

    return run


def test_every_mount_is_inside_the_job_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(tempfile, "tempdir", None)  # read TMPDIR again
    seen: dict[str, Any] = {}
    monkeypatch.setattr(subprocess, "run", fake_docker(seen))

    steps = pipeline.run_pipeline({"main.tf": "# empty\n"}, ROOT, outputs={})

    assert [s.name for s in steps] == ["fmt"]
    sources = [Path(split_mount(m)[0]) for m in seen["mounts"]]
    assert len(sources) == 4  # work, pipeline script, policies, out
    assert all(tmp_path in source.parents for source in sources)
    assert all(seen["files"].values()), "each mount existed while the container ran"
    script = (ROOT / "sandbox" / "pipeline.sh").read_text(encoding="utf-8")
    assert seen["script"] == script
    assert list(tmp_path.iterdir()) == [], "the job folder is removed afterwards"


def test_the_ai_script_is_staged_the_same_way(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(tempfile, "tempdir", None)
    seen: dict[str, Any] = {}
    monkeypatch.setattr(subprocess, "run", fake_docker(seen))

    pipeline.run_pipeline({"app/main.py": ""}, ROOT, script="ai_pipeline.sh")

    sources = [Path(split_mount(m)[0]) for m in seen["mounts"]]
    assert all(tmp_path in source.parents for source in sources)
    assert seen["script"] == (ROOT / "sandbox" / "ai_pipeline.sh").read_text(encoding="utf-8")
