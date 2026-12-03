"""Machine logs go to the cloud's logging service, from a package the owner has pinned
(brief section 9, FR-14)."""

from pathlib import Path

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.generate import aws, gcp
from cloudforge.generate.ansible import generate
from cloudforge.ir.models import ArchitectureIR

DESIGN = Path(__file__).parent / "golden" / "three_tier.json"
ROLE = "config/roles/baseline"
GROUP_VARS = "config/inventories/prod/group_vars/all.yml"


def design() -> ArchitectureIR:
    return ArchitectureIR.model_validate_json(DESIGN.read_text("utf-8"))


def config(catalog: Catalog, cloud: str) -> dict[str, str]:
    return generate(design(), catalog, cloud)


@pytest.mark.parametrize("cloud", ["aws", "gcp"])
def test_nothing_is_installed_until_a_pinned_package_is_named(catalog: Catalog, cloud: str) -> None:
    files = config(catalog, cloud)
    assert 'baseline_log_package_url: ""' in files[f"{ROLE}/defaults/main.yml"]
    assert "baseline_log_package_url | length > 0" in files[f"{ROLE}/tasks/main.yml"]
    logs = files[f"{ROLE}/tasks/logs.yml"]
    assert "sha256:[0-9a-f]{64}" in logs
    assert 'checksum: "{{ baseline_log_package_checksum }}"' in logs


def test_each_cloud_gets_its_own_agent(catalog: Catalog) -> None:
    assert "amazon-cloudwatch-agent" in config(catalog, "aws")[f"{ROLE}/tasks/logs.yml"]
    assert "google-cloud-ops-agent" in config(catalog, "gcp")[f"{ROLE}/tasks/logs.yml"]


def test_azure_says_that_logs_are_not_shipped(catalog: Catalog) -> None:
    files = config(catalog, "azure")
    assert "not configured" in files[f"{ROLE}/tasks/logs.yml"]
    assert "Log shipping to Azure Monitor is not configured" in files["config/README.md"]


def test_aws_machines_may_write_to_one_encrypted_log_group(catalog: Catalog) -> None:
    files = aws.generate(design(), catalog)
    group = files["infra/modules/observability/main.tf"]
    assert 'resource "aws_cloudwatch_log_group" "machines"' in group
    policy = files["infra/modules/security/main.tf"]
    assert "log-group:/${var.name}/machines:*" in policy
    name = design().project.name
    assert f"baseline_log_group: /{name}" in config(catalog, "aws")[GROUP_VARS]


def test_gcp_machines_may_write_logs(catalog: Catalog) -> None:
    assert (
        "roles/logging.logWriter"
        in gcp.generate(design(), catalog)["infra/modules/security/main.tf"]
    )
