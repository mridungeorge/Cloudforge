"""Validate a rendered project in the toolchain sandbox (brief section 12).

One fresh container per job: no network, read-only root, non-root user, CPU, memory and time
limits. Only files rendered from validated IR are handed to it.
"""

import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

IMAGE = "cloudforge-sandbox:dev"
TIMEOUT_SECONDS = 900


@dataclass(frozen=True)
class StepResult:
    name: str
    exit_code: int
    output: str

    @property
    def passed(self) -> bool:
        return self.exit_code == 0


class SandboxError(Exception):
    pass


def write_files(files: Mapping[str, str], target: Path) -> None:
    for name, text in files.items():
        path = (target / name).resolve()
        if not path.is_relative_to(target.resolve()):
            raise SandboxError(f"refusing to write outside the job folder: {name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def parse_steps(log: str) -> list[StepResult]:
    steps: list[StepResult] = []
    name = ""
    lines: list[str] = []
    for line in log.splitlines():
        if line.startswith("@@step "):
            name, lines = line.removeprefix("@@step "), []
        elif line.startswith("@@exit ") and name:
            steps.append(StepResult(name, int(line.removeprefix("@@exit ")), "\n".join(lines)))
            name = ""
        else:
            lines.append(line)
    if name:  # the container stopped in the middle of a step
        steps.append(StepResult(name, -1, "\n".join(lines)))
    return steps


def run_pipeline(
    files: Mapping[str, str],
    root: Path,
    outputs: dict[str, str] | None = None,
    script: str = "pipeline.sh",
) -> list[StepResult]:
    """``root`` is the repository root, which holds the pipeline script and the policies.

    With ``outputs``, the job also gets an empty writable /out folder of its own, and the text
    files the steps leave there (the rendered blueprint diagrams) are put into ``outputs``.
    """
    container = f"cloudforge-job-{uuid.uuid4().hex[:12]}"
    with tempfile.TemporaryDirectory(prefix="cloudforge-") as folder:
        work = Path(folder) / "work"
        work.mkdir()
        write_files(files, work)
        work.chmod(0o755)  # the sandbox user must be able to read it
        # Copies, so every mount is inside this folder: when the API itself runs in a container
        # and uses the host's Docker, only the temporary folder has to be shared (TMPDIR).
        staged = Path(folder) / "pipeline.sh"
        shutil.copyfile(root / "sandbox" / script, staged)
        staged.chmod(0o644)
        policies = Path(folder) / "policies"
        shutil.copytree(root / "packages" / "catalog" / "policies", policies)
        out = Path(folder) / "out"
        mounts = {work: "/work", staged: "/pipeline.sh", policies: "/policies"}
        command = [
            "docker", "run", "--rm", "--name", container,
            "--network", "none", "--read-only", "--tmpfs", "/tmp:exec,size=2g",
            "--memory", "4g", "--cpus", "2", "--pids-limit", "512",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        ]  # fmt: skip
        for source, destination in mounts.items():
            command += ["-v", f"{source}:{destination}:ro"]
        if outputs is not None:
            out.mkdir()
            out.chmod(0o777)  # written by the sandbox user, read back here
            command += ["-v", f"{out}:/out:rw"]
        command += [IMAGE, "bash", "/pipeline.sh"]
        try:
            done = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)
            raise SandboxError(f"validation took longer than {TIMEOUT_SECONDS}s") from error
        if outputs is not None:
            for path in sorted(out.rglob("*"), key=lambda p: p.parts):
                if path.is_file() and not path.is_symlink():
                    outputs[path.relative_to(out).as_posix()] = path.read_text("utf-8")
    steps = parse_steps(done.stdout)
    if not steps:
        raise SandboxError(done.stderr.strip() or "the sandbox produced no results")
    return steps
