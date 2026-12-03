"""Task runner behind the Makefile, so the same commands work without `make`."""

import json
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = sys.executable
POSTGRES_IMAGE = "postgres:17-alpine"


def run(*command: str, stdin: str | None = None) -> None:
    subprocess.run(command, cwd=ROOT, check=True, input=stdin, text=True, encoding="utf-8")


def dev() -> None:
    run(PY, "-m", "uvicorn", "cloudforge.main:app", "--app-dir", "apps/api", "--reload")


def test() -> None:
    run(PY, "-m", "pytest", "-q")


def lint() -> None:
    run(PY, "-m", "ruff", "check", ".")
    run(PY, "-m", "ruff", "format", "--check", ".")
    run(PY, "-m", "mypy")


def schemas() -> None:
    """Regenerate every committed JSON Schema from the Pydantic models."""
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from cloudforge.catalog.models import kind_json_schema, regions_json_schema
    from cloudforge.ir.schema import ir_json_schema

    for path, schema in (
        ("apps/web/schema/ir.schema.json", ir_json_schema()),
        ("packages/catalog/schema/kind.schema.json", kind_json_schema()),
        ("packages/catalog/schema/regions.schema.json", regions_json_schema()),
    ):
        target = ROOT / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {path}")


def db_test() -> None:
    """Apply the migrations to a throwaway Postgres and run the RLS checks (needs Docker)."""
    name = "cloudforge-db-test"
    remove = ["docker", "rm", "-f", name]
    subprocess.run(remove, capture_output=True, check=False)
    run(
        *("docker", "run", "-d", "--name", name, "--network", "none"),
        *("-e", "POSTGRES_HOST_AUTH_METHOD=trust", POSTGRES_IMAGE),
    )
    try:
        # Probe over TCP: the image's temporary init server only listens on the socket.
        ready = ["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"]
        for _ in range(60):
            if subprocess.run(ready, capture_output=True, check=False).returncode == 0:
                break
            time.sleep(1)
        else:
            raise SystemExit("postgres did not start")
        files = [
            ROOT / "supabase" / "tests" / "auth_shim.sql",
            *sorted((ROOT / "supabase" / "migrations").glob("*.sql")),
            ROOT / "supabase" / "tests" / "rls_test.sql",
        ]
        psql = ["docker", "exec", "-i", name, "psql", "-h", "127.0.0.1", "-U", "postgres"]
        for path in files:
            print(f"applying {path.name}", flush=True)
            run(*psql, "-v", "ON_ERROR_STOP=1", "-q", stdin=path.read_text(encoding="utf-8"))
        print("database checks passed")
    finally:
        subprocess.run(remove, capture_output=True, check=False)


def sandbox_build() -> None:
    """Build the toolchain image used to validate generated code (needs Docker and network)."""
    run("docker", "build", "-t", "cloudforge-sandbox:dev", "sandbox")


def golden() -> None:
    """Generate every golden design and run the full validation pipeline on it."""
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from cloudforge.catalog.loader import load_catalog
    from cloudforge.generate.bundle import build
    from cloudforge.generate.pipeline import run_pipeline
    from cloudforge.generate.snapshot import CASES, snapshot_name
    from cloudforge.ir.models import ArchitectureIR

    catalog = load_catalog(ROOT / "packages" / "catalog")
    failed = []
    # The golden designs plus one that exercises the kinds they do not use, per cloud.
    for cloud, path in CASES:
        label = snapshot_name(cloud, path)
        ir = ArchitectureIR.model_validate_json(path.read_text(encoding="utf-8"))
        files = build(cloud, ir, catalog)
        results = run_pipeline(files, ROOT)
        log = ROOT / ".data" / "golden" / f"{label}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(
            "".join(f"@@{r.name} {r.exit_code}\n{r.output}\n" for r in results), encoding="utf-8"
        )
        for result in results:
            print(f"{label:24} {result.name:20} {'ok' if result.passed else 'FAIL'}")
            if not result.passed:
                failed.append(f"{label}: {result.name}")
    if failed:
        raise SystemExit("golden failed (logs in .data/golden): " + ", ".join(failed))


def snapshots() -> None:
    """Rewrite the generated-file snapshots. Review the diff before committing."""
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from cloudforge.catalog.loader import load_catalog
    from cloudforge.generate.snapshot import update

    update(load_catalog(ROOT / "packages" / "catalog"))


def evals() -> None:
    """Golden interviews: live when credentials exist, otherwise the offline harness check."""
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from cloudforge.llm.client import credentials_available

    flags = ["--live"] if credentials_available() else []
    run(PY, "evals/run.py", *flags)


TASKS: dict[str, Callable[[], None]] = {
    "dev": dev,
    "test": test,
    "lint": lint,
    "schemas": schemas,
    "db-test": db_test,
    "sandbox-build": sandbox_build,
    "golden": golden,
    "snapshots": snapshots,
    "evals": evals,
}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in TASKS:
        raise SystemExit(f"usage: python tasks.py [{' | '.join(TASKS)}]")
    TASKS[sys.argv[1]]()
