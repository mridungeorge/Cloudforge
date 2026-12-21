"""Deployment files that tests can check without Docker or a cloud account (AFR-11, NFR-05)."""

import re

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
