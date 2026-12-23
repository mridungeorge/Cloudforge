"""Deployment files that tests can check without Docker or a cloud account (AFR-11, NFR-05)."""

import json
import re
from pathlib import Path

import yaml

from .conftest import ROOT


def test_the_api_image_holds_everything_the_api_reads() -> None:
    """The AI starter templates and the AI sandbox script were once missing from the image, so
    every AI export from a container would have failed."""
    dockerfile = (ROOT / "apps" / "api" / "Dockerfile").read_text(encoding="utf-8")
    copied = " ".join(re.findall(r"^COPY (?!--from)(.+)$", dockerfile, flags=re.MULTILINE))
    for needed in (
        "apps/api",
        "packages/catalog",
        "packages/templates",
        "config",
        "prompts",
        "sandbox/pipeline.sh",
        "sandbox/ai_pipeline.sh",
    ):
        assert needed in copied, f"apps/api/Dockerfile does not copy {needed}"
    assert "docker" in dockerfile and "/usr/local/bin/docker" in dockerfile


def test_the_api_shares_its_temporary_folder_with_the_host_at_the_same_path() -> None:
    """Sandbox bind mounts are resolved by the host's Docker (see test_sandbox_runner)."""
    compose = yaml.safe_load((ROOT / "deploy" / "gcp" / "compose.yaml").read_text("utf-8"))
    api = compose["services"]["api"]
    tmp = api["environment"]["TMPDIR"]
    assert f"{tmp}:{tmp}" in api["volumes"]
    assert "/var/run/docker.sock:/var/run/docker.sock" in api["volumes"]
    exposed = {name: service.get("ports", []) for name, service in compose["services"].items()}
    public = [p for ports in exposed.values() for p in ports if not p.startswith("127.0.0.1:")]
    assert all(p.split(":")[0] in ("80", "443") for p in public), "only Caddy faces the internet"
    assert not exposed["api"], "the API is reached through the web app only"


def test_every_github_variable_the_workflows_read_is_printed_or_documented() -> None:
    gcp = ROOT / "deploy" / "gcp"
    used = set()
    for name in ("gcp-deploy.yml", "gcp-terraform.yml"):
        text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
        used |= set(re.findall(r"vars\.([A-Z_]+)", text))
    outputs = (gcp / "terraform" / "outputs.tf").read_text(encoding="utf-8")
    block = outputs.split('output "github_variables"')[1].split("\n}\n")[0]
    printed = set(re.findall(r"^\s+([A-Z_]+)\s+=", block, flags=re.MULTILINE))
    readme = (gcp / "README.md").read_text(encoding="utf-8")
    terraform_workflow = (ROOT / ".github" / "workflows" / "gcp-terraform.yml").read_text("utf-8")
    for variable in sorted(used - printed):
        assert variable in readme or variable in terraform_workflow.split("\non:")[0], variable


def test_personal_values_reach_terraform_as_secrets_and_stay_out_of_plans() -> None:
    """The repository is public, and Actions logs print variables but mask secrets."""
    workflow = (ROOT / ".github" / "workflows" / "gcp-terraform.yml").read_text(encoding="utf-8")
    variables = (ROOT / "deploy" / "gcp" / "terraform" / "variables.tf").read_text("utf-8")
    for name, variable in (("CLOUDFORGE_ALERT_EMAIL", "alert_email"),
                           ("GCP_BILLING_ACCOUNT", "billing_account")):  # fmt: skip
        assert f"secrets.{name}" in workflow and f"vars.{name}" not in workflow
        block = variables.split(f'variable "{variable}"')[1].split("\n}")[0]
        assert re.search(r"sensitive\s*=\s*true", block), variable


def test_accounts_and_designs_are_kept_on_the_vm_disk_away_from_the_research_worker() -> None:
    """Without this the database sits on the container's read-only filesystem. The research
    worker reads web pages, so it must not reach the file that holds people's accounts."""
    gcp = ROOT / "deploy" / "gcp"
    services = yaml.safe_load((gcp / "compose.yaml").read_text("utf-8"))["services"]
    folder = services["api"]["environment"]["CLOUDFORGE_DB"].rsplit("/", 1)[0]
    mounts = dict(reversed(v.split(":")[:2]) for v in services["api"]["volumes"])
    host = mounts[folder]
    assert host.startswith("/srv/cloudforge/"), "on the VM disk, which is snapshotted daily"
    for name, service in services.items():
        if name != "api":
            assert not any(v.split(":")[0] == host for v in service.get("volumes", [])), name
    release = (gcp / "release.sh").read_text("utf-8")
    assert f"install -d -m 0700 -o 10001 -g 10001 {host}" in release


def test_terraform_cannot_replace_the_vm_that_holds_the_data() -> None:
    vm = (ROOT / "deploy" / "gcp" / "terraform" / "vm.tf").read_text("utf-8")
    assert re.search(r"^\s+deletion_protection\s*=\s*true", vm, flags=re.MULTILINE)


def test_the_release_names_the_account_it_connects_as() -> None:
    """The auth action hands gcloud a credentials file but no account name. With OS Login,
    `gcloud compute ssh` then crashed with "quote_from_bytes() expected bytes" (2026-12-21)."""
    path = ROOT / ".github" / "workflows" / "gcp-deploy.yml"
    deploy = yaml.safe_load(path.read_text("utf-8"))["jobs"]["deploy"]
    auth = next(s for s in deploy["steps"] if "/auth@" in s.get("uses", ""))
    assert deploy["env"].get("CLOUDSDK_CORE_ACCOUNT") == auth["with"]["service_account"]


def test_the_database_is_private_encrypted_backed_up_and_hard_to_delete() -> None:
    database = (ROOT / "deploy" / "gcp" / "terraform" / "database.tf").read_text("utf-8")
    for setting in (
        r"ipv4_enabled\s*=\s*false",
        r'ssl_mode\s*=\s*"ENCRYPTED_ONLY"',
        r"point_in_time_recovery_enabled\s*=\s*true",
        r"  deletion_protection\s*=\s*true",
        r"deletion_protection_enabled\s*=\s*true",
    ):
        assert re.search(setting, database), setting
    assert "sslmode=verify-ca" in database


def test_the_database_password_is_never_in_terraform_state() -> None:
    database = (ROOT / "deploy" / "gcp" / "terraform" / "database.tf").read_text("utf-8")
    assert 'ephemeral "random_password"' in database
    assert not re.search(r"^\s+(password|secret_data)\s*=", database, flags=re.MULTILINE)


def test_a_release_uses_the_database_file_the_api_mounts() -> None:
    gcp = ROOT / "deploy" / "gcp"
    api = yaml.safe_load((gcp / "compose.yaml").read_text("utf-8"))["services"]["api"]
    release = (gcp / "release.sh").read_text("utf-8")
    assert "/etc/cloudforge/db.env" in api["env_file"]
    assert f"python -m cloudforge.postgres {api['environment']['CLOUDFORGE_DB']}" in release
    mounts = dict(reversed(v.split(":")[:2]) for v in api["volumes"])
    database = (gcp / "terraform" / "database.tf").read_text("utf-8")
    found = re.search(r"sslrootcert=([^\"&]+)/ca\.pem", database)
    assert found and f"{mounts[found[1]]}/ca.pem" in release


def test_an_infrastructure_change_is_shown_before_it_is_approved() -> None:
    path = ROOT / ".github" / "workflows" / "gcp-terraform.yml"
    jobs = yaml.safe_load(path.read_text("utf-8"))["jobs"]
    assert "environment" not in jobs["plan"]
    assert not any("terraform apply" in s.get("run", "") for s in jobs["plan"]["steps"])
    assert jobs["apply"]["environment"] == "production" and "plan" in jobs["apply"]["needs"]


def test_the_public_site_is_invite_only() -> None:
    compose = yaml.safe_load((ROOT / "deploy" / "gcp" / "compose.yaml").read_text("utf-8"))
    assert compose["services"]["api"]["environment"]["CLOUDFORGE_INVITE_ONLY"] == "1"


def test_only_a_commit_on_main_is_deployed() -> None:
    """A hand-started deploy names any SHA; release.sh runs as root (audit F-35faac4172)."""
    path = ROOT / ".github" / "workflows" / "gcp-deploy.yml"
    steps = yaml.safe_load(path.read_text("utf-8"))["jobs"]["deploy"]["steps"]
    checkout = next(i for i, s in enumerate(steps) if "/checkout@" in s.get("uses", ""))
    assert steps[checkout]["with"]["fetch-depth"] == 0
    guard = next(i for i, s in enumerate(steps) if "merge-base --is-ancestor" in s.get("run", ""))
    first_remote = next(i for i, s in enumerate(steps) if "/auth@" in s.get("uses", ""))
    assert checkout < guard < first_remote


def test_cloud_workflows_pin_actions_to_a_commit() -> None:
    """These jobs hold production cloud identities; a moved tag must not change the code they run
    (security audit F-23031a4867)."""
    for name in ("gcp-deploy.yml", "gcp-terraform.yml"):
        text = (ROOT / ".github" / "workflows" / name).read_text("utf-8")
        for used in re.findall(r"uses:\s*(\S+)", text):
            assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", used), (name, used)


def _forwarded_allow_ips() -> str:
    dockerfile = (ROOT / "apps" / "api" / "Dockerfile").read_text(encoding="utf-8")
    assert "--forwarded-allow-ips" not in dockerfile, "set FORWARDED_ALLOW_IPS instead"
    assert "--proxy-headers" in dockerfile
    found = re.search(r"^ENV .*FORWARDED_ALLOW_IPS=(\S+)", dockerfile, flags=re.MULTILINE)
    assert found, "the API image must say which proxies it trusts"
    return found.group(1).strip("\"'")


def test_the_api_takes_the_client_address_only_from_its_own_proxies() -> None:
    """The sign-in and reset limits are keyed on the client address, so a client must not be able
    to choose it with its own X-Forwarded-For header."""
    from uvicorn.middleware.proxy_headers import _TrustedHosts

    trusted = _TrustedHosts(_forwarded_allow_ips())
    assert not trusted.always_trust
    # Caddy -> web -> API on the compose networks: the address Caddy saw is kept.
    assert "172.18.0.3" in trusted
    assert trusted.get_trusted_client_address("198.51.100.7, 172.18.0.2")[0] == "198.51.100.7"
    # A client that forges the header still ends up as itself.
    forged = "10.0.0.1, 198.51.100.7, 172.18.0.2"
    assert trusted.get_trusted_client_address(forged)[0] == "198.51.100.7"
    # A peer on a public address is not a proxy, so its header is ignored.
    assert "203.0.113.9" not in trusted


def test_railway_runs_one_api_process_while_limits_are_in_memory() -> None:
    """ratelimit.py counts in memory, so a second replica would double every limit."""
    railway = json.loads((ROOT / "deploy" / "railway" / "api.json").read_text("utf-8"))
    assert railway["deploy"]["numReplicas"] == 1


def test_every_job_with_a_cloud_identity_checks_the_commit_is_on_main() -> None:
    """A tag named `main` passes the workflow_run branch filter (audit X-1d6ec2bfe6)."""
    for name in ("gcp-deploy.yml", "gcp-terraform.yml"):
        jobs = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text("utf-8"))["jobs"]
        for job_name, job in jobs.items():
            steps = job.get("steps", [])
            auth = [i for i, s in enumerate(steps) if "/auth@" in s.get("uses", "")]
            if not auth:
                continue
            guard = [
                i for i, s in enumerate(steps) if "merge-base --is-ancestor" in s.get("run", "")
            ]
            assert guard and guard[0] < auth[0], (name, job_name)


def test_the_proxy_caps_the_size_of_a_request() -> None:
    caddy = (ROOT / "deploy" / "gcp" / "Caddyfile").read_text("utf-8")
    assert re.search(r"request_body\s*\{\s*max_size 10MB\s*\}", caddy)


def test_infrastructure_runs_plan_the_tip_of_main_and_apply_only_changes() -> None:
    """A change in an earlier commit of a push was skipped (audit X-e2f75a99d3)."""
    path = ROOT / ".github" / "workflows" / "gcp-terraform.yml"
    jobs = yaml.safe_load(path.read_text("utf-8"))["jobs"]
    tip = "\n".join(s.get("run", "") for s in jobs["changes"]["steps"])
    assert "git ls-remote" in tip and "refs/heads/main" in tip and "git diff" not in tip
    assert jobs["plan"]["if"] == "needs.changes.outputs.current == 'true'"
    plan = "\n".join(s.get("run", "") for s in jobs["plan"]["steps"])
    assert "-detailed-exitcode" in plan
    assert jobs["apply"]["if"] == "needs.plan.outputs.changes == 'true'"


def test_the_supabase_service_key_is_read_only_inside_an_environment() -> None:
    """Security audit X-0f9a2c11ea."""
    path = ROOT / ".github" / "workflows" / "ops-alerts.yml"
    job = yaml.safe_load(path.read_text("utf-8"))["jobs"]["check"]
    assert job["environment"] == "ops-alerts"


def test_old_images_are_removed_before_a_release_writes_to_the_disk() -> None:
    """The VM's disk filled up after 14 releases in two days (2026-12-23). release.sh removes
    every old release's images but the live one before it downloads the new one."""
    workflow = (ROOT / ".github" / "workflows" / "gcp-deploy.yml").read_text("utf-8")
    clean = workflow.index("docker image prune -f")
    assert clean < workflow.index("google_metadata_script_runner") < workflow.index("compute scp")
    # `prune -a` would also delete the export sandbox image, which no container holds.
    assert "prune -af" not in workflow
    script = (ROOT / "deploy" / "gcp" / "release.sh").read_text("utf-8")
    assert "prune -a" not in script
    assert script.index('keep_only "$previous"') < script.index('if fetch "$TAG"')
    assert script.index('if fetch "$TAG"') < script.index('keep_only "$TAG" "$previous"')


def test_a_failed_release_prints_no_container_logs() -> None:
    """The Actions log is public; containers' logs hold people's requests."""
    script = (ROOT / "deploy" / "gcp" / "release.sh").read_text("utf-8")
    assert 'compose -f "$LIVE/compose.yaml" logs' not in script


def test_releases_use_mains_scripts_and_refuse_ones_before_cloud_sql() -> None:
    workflow = (ROOT / ".github" / "workflows" / "gcp-deploy.yml").read_text("utf-8")
    deploy = workflow[workflow.index("  deploy:") :]
    assert "ref: main" in deploy and "ref: ${{ env.TAG }}" not in deploy
    assert "d572f6052c8583a74d29d861d03935781c0b713f" in deploy
    assert "needs.latest.outputs.go == 'true'" in deploy


def test_health_answers_503_when_the_database_does_not(tmp_path: Path) -> None:
    from cloudforge.main import app
    from cloudforge.projects import get_store
    from cloudforge.store import Store
    from fastapi.testclient import TestClient

    class Broken(Store):
        def ping(self) -> None:
            raise OSError("connection refused")

    client = TestClient(app)
    app.dependency_overrides[get_store] = lambda: Store(tmp_path / "ok.db")
    try:
        assert client.get("/health").json() == {"status": "ok"}
        app.dependency_overrides[get_store] = lambda: Broken(tmp_path / "broken.db")
        assert client.get("/health").status_code == 503
    finally:
        app.dependency_overrides.pop(get_store, None)
