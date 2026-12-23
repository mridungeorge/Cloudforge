"""Task runner behind the Makefile, so the same commands work without `make`."""

import json
import os
import shutil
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


WEB = ROOT / "apps" / "web"


def _pnpm() -> str | None:
    """pnpm, when the web app's packages are installed (`pnpm install` in apps/web)."""
    found = shutil.which("pnpm")
    return found if found and (WEB / "node_modules").is_dir() else None


def dev() -> None:
    """The API on :8000 and, when its packages are installed, the web app on :3000."""
    # Local accounts have no mail server, so reset links go to this console (cloudforge.mail).
    os.environ.setdefault("CLOUDFORGE_MAIL", "log")
    pnpm = _pnpm()
    web = subprocess.Popen([pnpm, "run", "dev"], cwd=WEB) if pnpm else None
    if web is None:
        print("apps/web has no node_modules: run `pnpm install` there to start the web app too")
    try:
        run(PY, "-m", "uvicorn", "cloudforge.main:app", "--app-dir", "apps/api", "--reload")
    finally:
        if web is not None:
            web.terminate()
            web.wait(timeout=10)


def test() -> None:
    run(PY, "-m", "pytest", "-q")


def lint() -> None:
    run(PY, "-m", "ruff", "check", ".")
    run(PY, "-m", "ruff", "format", "--check", ".")
    run(PY, "-m", "mypy")
    pnpm = _pnpm()
    if pnpm:  # the web app's static check is its type check (tsc --noEmit)
        subprocess.run([pnpm, "run", "typecheck"], cwd=WEB, check=True)
    elif os.environ.get("CLOUDFORGE_REQUIRE_WEB"):
        raise SystemExit("apps/web has no node_modules; run `pnpm install` before `make lint`")
    else:  # CI type-checks the web app in its own job
        print("skipped the web type check: apps/web has no node_modules")


def schemas() -> None:
    """Regenerate every committed JSON Schema from the Pydantic models."""
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from cloudforge.ai.catalog import ai_kind_json_schema
    from cloudforge.ai.schema import ai_file_schemas, ai_ir_json_schema
    from cloudforge.catalog.models import kind_json_schema, regions_json_schema
    from cloudforge.catalog_schemas import FILE_SCHEMAS
    from cloudforge.ir.schema import ir_json_schema

    for path, schema in (
        ("apps/web/schema/ir.schema.json", ir_json_schema()),
        ("apps/web/schema/ai-ir.schema.json", ai_ir_json_schema()),
        ("packages/catalog/ai/schema/kind.schema.json", ai_kind_json_schema()),
        ("packages/catalog/schema/kind.schema.json", kind_json_schema()),
        ("packages/catalog/schema/regions.schema.json", regions_json_schema()),
        *(
            (f"packages/catalog/schema/{name}.schema.json", make())
            for name, (_, make) in FILE_SCHEMAS.items()
        ),
        *(
            (f"packages/catalog/ai/schema/{name}.schema.json", make())
            for name, (_, make) in ai_file_schemas().items()
        ),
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
            *sorted((ROOT / "supabase" / "migrations").glob("*.sql"), key=lambda p: p.parts),
            ROOT / "supabase" / "tests" / "rls_test.sql",
        ]
        psql = ["docker", "exec", "-i", name, "psql", "-h", "127.0.0.1", "-U", "postgres"]
        for path in files:
            print(f"applying {path.name}", flush=True)
            run(*psql, "-v", "ON_ERROR_STOP=1", "-q", stdin=path.read_text(encoding="utf-8"))
        print("database checks passed")
    finally:
        subprocess.run(remove, capture_output=True, check=False)


def db_rehearsal() -> None:
    """Restore and rollback rehearsal on a throwaway Postgres (NFR-02, NFR-18; needs Docker).

    Builds the previous release's schema with data, backs it up, applies the newest migration,
    then restores the backup into a fresh database (rollback) and restores a backup of the
    upgraded database (disaster recovery), checking the data each time and timing the restores.
    """
    name = "cloudforge-db-rehearsal"
    remove = ["docker", "rm", "-f", name]
    subprocess.run(remove, capture_output=True, check=False)
    run(
        *("docker", "run", "-d", "--name", name, "--network", "none"),
        *("-e", "POSTGRES_HOST_AUTH_METHOD=trust", POSTGRES_IMAGE),
    )
    tests = ROOT / "supabase" / "tests"
    migrations = sorted((ROOT / "supabase" / "migrations").glob("*.sql"), key=lambda p: p.parts)

    def psql(database: str, path: Path) -> None:
        run(
            *("docker", "exec", "-i", name, "psql", "-h", "127.0.0.1", "-U", "postgres"),
            *("-d", database, "-v", "ON_ERROR_STOP=1", "-q"),
            stdin=path.read_text(encoding="utf-8"),
        )

    def sh(command: str) -> None:
        run("docker", "exec", name, "sh", "-ec", command)

    try:
        ready = ["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"]
        for _ in range(60):
            if subprocess.run(ready, capture_output=True, check=False).returncode == 0:
                break
            time.sleep(1)
        else:
            raise SystemExit("postgres did not start")
        connect = "-h 127.0.0.1 -U postgres"
        print(f"previous release: {len(migrations) - 1} migrations, then data", flush=True)
        for path in [tests / "auth_shim.sql", *migrations[:-1], tests / "rehearsal_seed.sql"]:
            psql("postgres", path)
        sh(f"pg_dump {connect} -Fc -f /tmp/before.dump postgres")
        print(f"release: {migrations[-1].name}", flush=True)
        psql("postgres", migrations[-1])
        psql("postgres", tests / "rehearsal_check.sql")

        print("rollback: restore the pre-release backup into a fresh database", flush=True)
        started = time.monotonic()
        sh(f"createdb {connect} rollback && pg_restore {connect} -d rollback --exit-on-error "
           "/tmp/before.dump")  # fmt: skip
        psql("rollback", tests / "rehearsal_check.sql")
        print(f"rollback restored in {time.monotonic() - started:.1f} s", flush=True)

        print("recovery: back up the release and restore it elsewhere", flush=True)
        sh(f"pg_dump {connect} -Fc -f /tmp/after.dump postgres")
        started = time.monotonic()
        sh(f"createdb {connect} recovered && pg_restore {connect} -d recovered --exit-on-error "
           "/tmp/after.dump")  # fmt: skip
        psql("recovered", tests / "rehearsal_check.sql")
        print(f"recovery restored in {time.monotonic() - started:.1f} s", flush=True)
        print("rehearsal passed")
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
    import time

    failed = []
    limit = 240  # NFR-05: generation and validation under 4 minutes
    # The golden designs plus one that exercises the kinds they do not use, per cloud.
    for cloud, path in CASES:
        label = snapshot_name(cloud, path)
        ir = ArchitectureIR.model_validate_json(path.read_text(encoding="utf-8"))
        started = time.monotonic()
        files = build(cloud, ir, catalog)
        rendered: dict[str, str] = {}
        results = run_pipeline(files, ROOT, rendered)
        seconds = time.monotonic() - started
        print(f"{label:24} {'took':20} {seconds:.0f} s")
        if seconds > limit:
            failed.append(f"{label}: took {seconds:.0f} s, over {limit} s")
        log = ROOT / ".data" / "golden" / f"{label}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        for name, text in rendered.items():  # the blueprint diagrams, to look at
            page = ROOT / ".data" / "golden" / label / name
            page.parent.mkdir(parents=True, exist_ok=True)
            page.write_text(text, encoding="utf-8")
        log.write_text(
            "".join(f"@@{r.name} {r.exit_code}\n{r.output}\n" for r in results), encoding="utf-8"
        )
        for result in results:
            print(f"{label:24} {result.name:20} {'ok' if result.passed else 'FAIL'}")
            if not result.passed:
                failed.append(f"{label}: {result.name}")
    # The policies must also reject what they are for, not only pass the golden designs.
    checked = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "tests/test_policies.py",
            "tests/test_blueprint_delta.py",
        ],
        cwd=ROOT / "apps" / "api",
        env=os.environ | {"CLOUDFORGE_REQUIRE_SANDBOX": "1"},
    )
    if checked.returncode:
        failed.append("sandbox self-tests (policies, blueprint delta)")
    if failed:
        raise SystemExit("golden failed (logs in .data/golden): " + ", ".join(failed))


def infracost() -> None:
    """Cross-check the engine against Infracost on every golden design (needs INFRACOST_API_KEY,
    Docker and a network). A gap above 10% on a compared node fails."""
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from cloudforge.catalog.loader import load_catalog
    from cloudforge.generate.bundle import build
    from cloudforge.generate.snapshot import CASES, snapshot_name
    from cloudforge.ir.models import ArchitectureIR
    from cloudforge.pricing.crosscheck import COMPARED, crosscheck

    if not os.environ.get("INFRACOST_API_KEY"):
        raise SystemExit("INFRACOST_API_KEY is not set: the cross-check needs an Infracost key")
    catalog = load_catalog(ROOT / "packages" / "catalog")
    failed = []
    for cloud, path in CASES:
        if cloud not in COMPARED:
            continue
        label = snapshot_name(cloud, path)
        ir = ArchitectureIR.model_validate_json(path.read_text(encoding="utf-8"))
        step = crosscheck(build(cloud, ir, catalog), ir, catalog, cloud)
        if step is None:
            print(f"{label}: no price book for {cloud}; skipped")
            continue
        print(f"== {label}\n{step.output}")
        if not step.passed:
            failed.append(label)
    if failed:
        raise SystemExit("cost cross-check failed: " + ", ".join(failed))


def purge() -> None:
    """Apply the customer-data retention settings (CLOUDFORGE_RETAIN_CHAT_DAYS, default 365, and
    CLOUDFORGE_RETAIN_CALL_DAYS, default 400) to the configured store."""
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from cloudforge.project_data_api import cutoffs
    from cloudforge.projects_store import get_store

    chat_before, calls_before = cutoffs()
    removed = get_store().purge(chat_before, calls_before)
    print(", ".join(f"{table}: {count} removed" for table, count in removed.items()))


def lab_test() -> None:
    """Run each golden design's lab on kind: probe, then drain a zone (needs Docker, kind, bash).

    One design at a time, with LAB_PROFILE=small, so it fits on a laptop. For designs with a
    database the drained zone is the one holding its primary, so the drill covers failover.
    """
    import tempfile

    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from cloudforge.catalog.loader import load_catalog
    from cloudforge.generate import lab
    from cloudforge.ir.models import ArchitectureIR

    bash = shutil.which("bash") or "bash"
    git_bash = (
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Git" / "bin" / "bash.exe"
    )
    if os.name == "nt" and git_bash.exists():
        bash = str(git_bash)  # system32\bash.exe is WSL, which cannot see Docker Desktop's kind
    catalog = load_catalog(ROOT / "packages" / "catalog")
    environment = os.environ | {"LAB_PROFILE": "small", "MSYS_NO_PATHCONV": "1"}
    failed = []
    for path in sorted(
        (ROOT / "apps" / "api" / "tests" / "golden").glob("*.json"), key=lambda p: p.parts
    ):
        ir = ArchitectureIR.model_validate_json(path.read_text(encoding="utf-8"))
        files = lab.generate(ir, catalog)
        with tempfile.TemporaryDirectory() as folder:
            for name, text in files.items():
                target = Path(folder) / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8", newline="\n")
            work = Path(folder) / "lab"

            def step(*arguments: str, work: Path = work, design: str = path.stem) -> bool:
                print(f"== {design}: lab.sh {' '.join(arguments)}", flush=True)
                command = [bash, "lab.sh", *arguments]
                return subprocess.run(command, cwd=work, env=environment).returncode == 0

            try:
                if not step("up"):
                    failed.append(f"{path.stem}: up")
                    continue
                if ir.placement.zones > 1:
                    zone = "zone-a"
                    databases = [
                        n for n in ir.nodes if n.kind in ("sql_database", "nosql_database")
                    ]
                    if databases:
                        node = subprocess.run(
                            ["kubectl", "--context", f"kind-{lab.CLUSTER}", "-n", lab.NAMESPACE,
                             "get", "pod", f"{lab.dns(databases[0].id)}-0",
                             "-o", "jsonpath={.spec.nodeName}"],
                            capture_output=True, text=True, check=False,
                        ).stdout  # fmt: skip
                        zone = subprocess.run(
                            ["kubectl", "--context", f"kind-{lab.CLUSTER}", "get", "node", node,
                             "-o", "jsonpath={.metadata.labels.topology\\.kubernetes\\.io/zone}"],
                            capture_output=True, text=True, check=False,
                        ).stdout or zone  # fmt: skip
                    if not step("drill", "drain-zone", zone):
                        failed.append(f"{path.stem}: drain {zone}")
                    if not step("probe"):
                        failed.append(f"{path.stem}: probe after the drill")
            finally:
                step("down")
    if failed:
        raise SystemExit("lab test failed: " + ", ".join(failed))
    print("lab test passed")


CONVERGE_IMAGE = "cloudforge-converge:dev"


def _recap(output: str) -> tuple[int, int]:
    import re

    found = re.search(r"changed=(\d+)\s+unreachable=(\d+)\s+failed=(\d+)", output)
    if found is None:
        raise SystemExit("converge: no play recap in the output")
    return int(found[1]), int(found[2]) + int(found[3])


def _changed_tasks(output: str) -> list[str]:
    """The names of the tasks that reported a change, from ansible-playbook's default output."""
    import re

    changed, task = [], ""
    for line in output.splitlines():
        if heading := re.match(r"(?:TASK|RUNNING HANDLER) \[(.+?)\]", line):
            task = heading[1]
        elif line.startswith("changed:") and task and task not in changed:
            changed.append(task)
    return changed


def converge() -> None:
    """Phase 6 done-when: apply the three-tier design's Ansible roles twice to an Ubuntu 24.04
    machine running systemd, with services and the firewall managed; the second run must change
    nothing. Then check the services and the firewall are really up. Needs Docker."""
    import yaml

    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from cloudforge.catalog.loader import load_catalog
    from cloudforge.generate.bundle import build
    from cloudforge.ir.models import ArchitectureIR

    catalog = load_catalog(ROOT / "packages" / "catalog")
    golden = ROOT / "apps" / "api" / "tests" / "golden" / "three_tier.json"
    ir = ArchitectureIR.model_validate_json(golden.read_text("utf-8"))
    files = build("aws", ir, catalog)
    work = ROOT / ".data" / "converge"
    shutil.rmtree(work, ignore_errors=True)
    for name, text in files.items():
        if name.startswith("config/"):
            path = work / name.removeprefix("config/")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, "utf-8", newline="\n")
    play = yaml.safe_load((work / "molecule" / "default" / "converge.yml").read_text("utf-8"))
    play[0]["hosts"] = "localhost"
    play[0]["connection"] = "local"
    play[0]["vars"] = {name: True for name in play[0]["vars"]}  # services and firewall on
    (work / "converge-systemd.yml").write_text(yaml.safe_dump(play, sort_keys=False), "utf-8")
    roles = play[0]["roles"]

    run("docker", "build", "-q", "-t", CONVERGE_IMAGE, str(ROOT / "sandbox" / "converge"))
    name = "cloudforge-converge"
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    run("docker", "run", "-d", "--name", name, "--privileged", "--cgroupns=host",
        "-v", "/sys/fs/cgroup:/sys/fs/cgroup:rw", "--tmpfs", "/run", "--tmpfs", "/run/lock",
        "-v", f"{work}:/work", CONVERGE_IMAGE)  # fmt: skip
    env = ["-e", "ANSIBLE_ROLES_PATH=/work/roles", "-e", "ANSIBLE_INVENTORY_ENABLED=host_list",
           "-e", "ANSIBLE_FORCE_COLOR=0"]  # fmt: skip
    playbook = [*env, "-w", "/work", name, "/opt/ansible/bin/ansible-playbook", "-i", "localhost,",
                "converge-systemd.yml"]  # fmt: skip
    try:
        subprocess.run(["docker", "exec", name, "systemctl", "is-system-running", "--wait"],
                       capture_output=True, timeout=120)  # fmt: skip
        changes = []
        for attempt in (1, 2):
            done = subprocess.run(["docker", "exec", *playbook], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")  # fmt: skip
            changed, failed = _recap(done.stdout)
            print(f"converge run {attempt}: changed={changed} failed={failed}")
            if done.returncode or failed:
                print(done.stdout[-4000:], done.stderr[-2000:])
                raise SystemExit(f"converge: run {attempt} failed")
            changes.append(changed)
        if changes[1]:
            print("changed on the second run:", "; ".join(_changed_tasks(done.stdout)) or "?")
            print(done.stdout[-6000:])
            raise SystemExit(f"converge: the second run changed {changes[1]} things")
        # auditd is skipped in a container; the kernel audit system is the host's.
        units = ["chrony", "nginx", "ssh"]
        active = subprocess.run(["docker", "exec", name, "systemctl", "is-active", *units],
                                capture_output=True, text=True)  # fmt: skip
        firewall = subprocess.run(["docker", "exec", name, "ufw", "status"],
                                  capture_output=True, text=True)  # fmt: skip
        states = dict(zip(units, active.stdout.split(), strict=False))
        print(f"services: {states}; firewall: {firewall.stdout.splitlines()[:1]}")
        if (
            any(state != "active" for state in states.values())
            or "Status: active" not in firewall.stdout
        ):
            raise SystemExit("converge: a service or the firewall is not running")
        print(f"converge passed: roles {', '.join(roles)}; second run changed nothing")
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


def journey() -> None:
    """Phase 7 done-when, the machine half: sign up, start from the three-tier reference design,
    export, wait for the sandbox to validate it and download the zip. Needs Docker and the sandbox
    image. Fails past 15 minutes; the clicks themselves are covered by onboarding.spec.ts."""
    import tempfile

    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from cloudforge.main import app
    from cloudforge.projects import get_store
    from cloudforge.store import Store
    from fastapi.testclient import TestClient

    limit = 15 * 60
    golden = ROOT / "apps" / "api" / "tests" / "golden" / "three_tier.json"
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder) / "journey.db")
        app.dependency_overrides[get_store] = lambda: store
        try:
            client = TestClient(app)
            started = time.monotonic()
            account = {"email": "journey@example.com", "password": "a long enough password"}
            client.post("/v1/auth/signup", json=account).raise_for_status()
            ir = json.loads(golden.read_text("utf-8"))
            made = client.post("/v1/projects", json={"name": "first design", "ir": ir})
            made.raise_for_status()
            started_job = client.post(f"/v1/projects/{made.json()['id']}/export")
            started_job.raise_for_status()
            job = started_job.json()["id"]
            while (body := client.get(f"/v1/exports/{job}").json())["status"] == "running":
                if time.monotonic() - started > limit:
                    raise SystemExit("journey: still validating after 15 minutes")
                time.sleep(2)
            if body["status"] != "passed":
                raise SystemExit(f"journey: export {body['status']}: {body.get('message')}")
            client.get(f"/v1/exports/{job}/download").raise_for_status()
            seconds = time.monotonic() - started
        finally:
            app.dependency_overrides.clear()
    steps = len(body["steps"])
    print(f"journey: sign-up to a validated download in {seconds:.0f} s ({steps} steps passed)")
    if seconds > limit:
        raise SystemExit("journey: over 15 minutes")


def render() -> None:
    """Write one golden design's bundle to a folder: render <design> <cloud> <folder>."""
    if len(sys.argv) != 5:
        raise SystemExit("usage: tasks.py render <design> <aws|azure|gcp> <folder>")
    design, cloud, folder = sys.argv[2:5]
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from cloudforge.catalog.loader import load_catalog
    from cloudforge.generate.bundle import build
    from cloudforge.ir.models import ArchitectureIR

    source = ROOT / "apps" / "api" / "tests" / "golden" / f"{design}.json"
    ir = ArchitectureIR.model_validate_json(source.read_text("utf-8"))
    target = Path(folder)
    for name, text in build(cloud, ir, load_catalog(ROOT / "packages" / "catalog")).items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {design} for {cloud} to {target}")


def snapshots() -> None:
    """Rewrite the generated-file snapshots. Review the diff before committing."""
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from cloudforge.catalog.loader import load_catalog
    from cloudforge.deployment_review import write as write_deployment_review
    from cloudforge.generate.snapshot import update
    from cloudforge.landing import write, write_web_fixture

    catalog = load_catalog(ROOT / "packages" / "catalog")
    update(catalog)
    write(catalog)  # the landing page's figures follow the catalogue and its prices
    write_deployment_review(catalog)  # so does the deployment review's self-design
    write_web_fixture(catalog)  # the Terraform importer is tested against the real catalogue


def evals() -> None:
    """Golden interviews and adversarial inputs: live when credentials exist, otherwise the
    offline harness check."""
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from cloudforge.llm.client import credentials_available

    flags = ["--live"] if credentials_available() else []
    run(PY, "evals/run.py", *flags)
    run(PY, "evals/adversarial.py", *flags)
    run(PY, "evals/ai_run.py", *flags)
    run(PY, "evals/research.py", *flags)


SUPABASE_CLI = "supabase@3.5.0"


def _supabase(*arguments: str) -> list[str]:
    npx = shutil.which("npx")
    if npx is None:
        raise SystemExit("npx (Node.js) is needed for the Supabase CLI")
    return [npx, "--yes", SUPABASE_CLI, *arguments]


def _supabase_env() -> dict[str, str]:
    """The running local stack's address and keys, read from the CLI and never written down."""
    result = subprocess.run(
        _supabase("status", "-o", "env"), cwd=ROOT, capture_output=True, text=True, check=False
    )
    values = dict(
        line.split("=", 1) for line in result.stdout.splitlines() if "=" in line.split(" ")[0]
    )
    values = {k: v.strip().strip('"') for k, v in values.items()}
    wanted = {
        "SUPABASE_URL": "API_URL",
        "SUPABASE_ANON_KEY": "ANON_KEY",
        "SUPABASE_SERVICE_ROLE_KEY": "SERVICE_ROLE_KEY",
    }
    if not set(wanted.values()) <= values.keys():
        raise SystemExit("local Supabase is not running; use: python tasks.py supabase-start")
    return os.environ | {name: values[key] for name, key in wanted.items()}


def supabase_start() -> None:
    """Start the local stack and apply any new migrations (needs Docker)."""
    run(*_supabase("start"))
    run(*_supabase("migration", "up"))


def supabase_stop() -> None:
    """Stop the local stack. Its data is kept."""
    run(*_supabase("stop"))


def supabase_test() -> None:
    """Run the API tests that need the local stack."""
    env = _supabase_env() | {"CLOUDFORGE_SUPABASE_TEST": "1"}
    command = [sys.executable, "-m", "pytest", "-q", "apps/api/tests/test_supabase.py"]
    subprocess.run(command, cwd=ROOT, check=True, env=env)


def dev_supabase() -> None:
    """The API on :8000 using the local Supabase."""
    command = [sys.executable, "-m", "uvicorn", "cloudforge.main:app", "--reload"]
    command += ["--app-dir", "apps/api", "--port", "8000"]
    subprocess.run(command, cwd=ROOT, check=True, env=_supabase_env())


def trace() -> None:
    """Write docs/TRACEABILITY.md: each requirement with the tests and records that cover it."""
    sys.path.insert(0, str(ROOT / "apps" / "api"))
    from cloudforge.traceability import render

    out = ROOT / "docs" / "TRACEABILITY.md"
    out.write_text(render(ROOT), encoding="utf-8", newline="\n")
    print(f"wrote {out.relative_to(ROOT)}")


TASKS: dict[str, Callable[[], None]] = {
    "dev": dev,
    "test": test,
    "lint": lint,
    "schemas": schemas,
    "db-test": db_test,
    "db-rehearsal": db_rehearsal,
    "sandbox-build": sandbox_build,
    "golden": golden,
    "infracost": infracost,
    "purge": purge,
    "lab-test": lab_test,
    "journey": journey,
    "converge": converge,
    "render": render,
    "supabase-start": supabase_start,
    "supabase-stop": supabase_stop,
    "supabase-test": supabase_test,
    "dev-supabase": dev_supabase,
    "snapshots": snapshots,
    "evals": evals,
    "trace": trace,
}

if __name__ == "__main__":
    if (
        len(sys.argv) < 2
        or sys.argv[1] not in TASKS
        or (len(sys.argv) > 2 and sys.argv[1] != "render")
    ):
        raise SystemExit(f"usage: python tasks.py [{' | '.join(TASKS)}]")
    TASKS[sys.argv[1]]()
