"""The Conftest policies catch what brief section 12 names: required tags, allowed regions for the
residency setting, encryption on and no public storage. Covers NFR-10 and NFR-13.

The policies run in the sandbox image. `python tasks.py golden` builds it and runs this file with
CLOUDFORGE_REQUIRE_SANDBOX=1, so CI cannot skip it; elsewhere it is skipped without the image."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
IMAGE = "cloudforge-sandbox:dev"


def _image() -> bool:
    if not shutil.which("docker"):
        return False
    found = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True)
    return found.returncode == 0


pytestmark = pytest.mark.skipif(
    os.environ.get("CLOUDFORGE_REQUIRE_SANDBOX") != "1" and not _image(),
    reason="needs the sandbox image (python tasks.py sandbox-build)",
)

TAGS = """locals {
  tags = {
    project     = "shop"
    environment = var.environment
    owner       = var.owner
    cost_center = var.cost_center
    managed_by  = "terraform"
  }
}
"""
LABELS = TAGS.replace("tags = {", "labels = {")
AWS_PROVIDER = """provider "aws" {
  region = var.region

  default_tags {
    tags = local.tags
  }
}
"""
REGION = """variable "region" {
  type    = string
  default = "ap-southeast-2"
}
"""
DATA = {"cloudforge": {"allowed_regions": ["ap-southeast-2"], "global_regions": ["us-east-1"]}}


def conftest(files: dict[str, str], data: dict[str, Any] | None, tmp_path: Path) -> str:
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if data is not None:
        (tmp_path / "policy").mkdir()
        (tmp_path / "policy" / "data.json").write_text(json.dumps(data), encoding="utf-8")
    # pytest makes tmp_path 0700; on Linux the sandbox user could not enter it.
    tmp_path.chmod(0o755)
    policies = ROOT / "packages" / "catalog" / "policies"
    script = (
        "cd /w && find . -name '*.tf' -print0 | xargs -0 conftest test --parser hcl2 "
        "--policy /policies --no-color --combine"
        + (" --data /w/policy" if data is not None else "")
    )
    done = subprocess.run(
        ["docker", "run", "--rm", "--network", "none",
         "-v", f"{tmp_path}:/w:ro", "-v", f"{policies}:/policies:ro",
         IMAGE, "bash", "-c", script],
        capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    return done.stdout + done.stderr


def aws_root(extra: str = "", provider: str = AWS_PROVIDER, tags: str = TAGS) -> dict[str, str]:
    return {
        "envs/prod/locals.tf": tags,
        "envs/prod/providers.tf": provider,
        "envs/prod/variables.tf": REGION,
        "envs/prod/main.tf": extra or "# nothing\n",
        "bootstrap/tags.tf": tags,
    }


def test_a_compliant_root_passes(tmp_path: Path) -> None:
    out = conftest(aws_root(), DATA, tmp_path)
    assert "FAIL" not in out, out


def test_missing_policy_data_fails(tmp_path: Path) -> None:
    assert "no allowed regions" in conftest(aws_root(), None, tmp_path)


def test_a_missing_tag_fails(tmp_path: Path) -> None:
    out = conftest(
        aws_root(tags=TAGS.replace("    cost_center = var.cost_center\n", "")), DATA, tmp_path
    )
    assert "lacks cost_center" in out


def test_a_provider_without_default_tags_fails(tmp_path: Path) -> None:
    out = conftest(
        aws_root(provider='provider "aws" {\n  region = var.region\n}\n'), DATA, tmp_path
    )
    assert "no default_tags" in out


def test_a_region_outside_residency_fails(tmp_path: Path) -> None:
    files = aws_root()
    files["envs/prod/variables.tf"] = REGION.replace("ap-southeast-2", "us-west-2")
    assert "outside the residency allow-list" in conftest(files, DATA, tmp_path)


def test_a_literal_resource_region_outside_residency_fails(tmp_path: Path) -> None:
    extra = 'resource "google_storage_bucket" "b" {\n  name     = "b"\n  location = "US"\n}\n'
    out = conftest(aws_root(extra), DATA, tmp_path)
    assert "sets location US" in out


def test_the_global_alias_may_use_us_east_1_only(tmp_path: Path) -> None:
    other = (
        AWS_PROVIDER
        + 'provider "aws" {\n  alias  = "global"\n  region = "us-east-1"\n'
        + "\n  default_tags {\n    tags = local.tags\n  }\n}\n"
    )
    assert "FAIL" not in conftest(aws_root(provider=other), DATA, tmp_path)


def test_a_public_or_unencrypted_bucket_fails(tmp_path: Path) -> None:
    extra = 'resource "aws_s3_bucket" "logs" {\n  bucket_prefix = "logs"\n}\n'
    out = conftest(aws_root(extra), DATA, tmp_path)
    assert "no complete public access block" in out
    assert "no server-side encryption" in out


def test_an_unencrypted_cache_fails(tmp_path: Path) -> None:
    extra = (
        'resource "aws_elasticache_replication_group" "c" {\n'
        "  at_rest_encryption_enabled = true\n  transit_encryption_enabled = false\n}\n"
    )
    assert "not encrypted in transit" in conftest(aws_root(extra), DATA, tmp_path)


def test_azure_untagged_and_weak_tls_fail(tmp_path: Path) -> None:
    extra = (
        'resource "azurerm_storage_account" "s" {\n  min_tls_version = "TLS1_0"\n}\n'
        'resource "azurerm_linux_virtual_machine" "vm" {\n  tags = local.tags\n}\n'
    )
    out = conftest(aws_root(extra), DATA, tmp_path)
    assert "azurerm_storage_account.s has no tags" in out
    assert "must require TLS 1.2" in out
    assert "encrypt its disks at the host" in out


def test_gcp_labels_and_encrypted_connections_fail(tmp_path: Path) -> None:
    files = aws_root(
        'resource "google_sql_database_instance" "db" {\n  settings {\n    ip_configuration {\n'
        '      ipv4_enabled = false\n      ssl_mode     = "ALLOW_UNENCRYPTED_AND_ENCRYPTED"\n'
        "    }\n  }\n}\n"
        'resource "google_redis_instance" "c" {\n  name = "c"\n}\n',
        provider='provider "google" {\n  region = var.region\n}\n',
        tags=LABELS,
    )
    out = conftest(files, DATA, tmp_path)
    assert "provider google has no default_labels" in out
    assert "accept encrypted connections only" in out
    assert "cache c must encrypt traffic" in out
