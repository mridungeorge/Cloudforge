"""Single VM, Kubernetes and static site on Google Cloud (FR-13)."""

import re
from pathlib import Path

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.generate.ansible import generate as ansible
from cloudforge.generate.common import GenerationError
from cloudforge.generate.gcp import generate
from cloudforge.ir.models import ArchitectureIR

DESIGN = Path(__file__).parent / "gcp" / "gcp_extras.json"
LOCALS = "infra/envs/dev/locals.tf"


def design() -> ArchitectureIR:
    return ArchitectureIR.model_validate_json(DESIGN.read_text("utf-8"))


@pytest.fixture
def files(catalog: Catalog) -> dict[str, str]:
    return generate(design(), catalog)


def test_each_node_is_built_and_traceable(files: dict[str, str]) -> None:
    for node in ("box", "cluster", "site"):
        assert f"# ir node: {node}" in files[LOCALS]
    compute = files["infra/modules/compute/main.tf"]
    assert 'resource "google_compute_instance" "this"' in compute
    assert 'resource "google_container_cluster" "this"' in compute


def test_the_plan_counts_the_new_resources(files: dict[str, str]) -> None:
    plan = files["infra/envs/dev/tests/plan.tftest.hcl"]
    for label in ("virtual machines", "clusters", "static sites"):
        assert label in plan


def test_the_cluster_is_private_and_scales_as_designed(files: dict[str, str]) -> None:
    compute = files["infra/modules/compute/main.tf"]
    assert re.search(r"enable_private_endpoint\s+= true", compute)
    assert "total_min_node_count" in compute and "total_max_node_count" in compute
    assert re.search(r'version\s*=\s*"1\.35"', files[LOCALS])


def test_the_machine_is_reached_through_iap_only(files: dict[str, str]) -> None:
    assert "35.235.240.0/20" in files[LOCALS]
    assert "access_config" not in files["infra/modules/compute/main.tf"]


def test_what_the_design_cannot_have_is_stated(files: dict[str, str]) -> None:
    readme = files["infra/README.md"]
    assert "`cluster`" in readme and "Workload Identity" in readme


def test_single_vms_are_in_the_ansible_inventory(catalog: Catalog) -> None:
    found = ansible(design(), catalog, "gcp")
    assert "labels.role" in found["config/inventories/dev/gcp_compute.yml"]


def test_a_cluster_needs_nat_egress(catalog: Catalog) -> None:
    data = design().model_dump(by_alias=True, mode="json")
    data["nodes"] = [n for n in data["nodes"] if n["id"] != "nat"]
    with pytest.raises(GenerationError, match="NAT"):
        generate(ArchitectureIR.model_validate(data), catalog)


def test_the_site_bucket_is_private_and_only_the_balancer_reads_it(files: dict[str, str]) -> None:
    site = files["infra/modules/site/main.tf"]
    assert 'public_access_prevention    = "enforced"' in site
    assert "@https-lb.iam.gserviceaccount.com" in site
    assert "roles/storage.objectViewer" in site and "FORCE_CACHE_ALL" in site
    assert "allUsers" not in "\n".join(files.values())
    assert "`site`" in files["infra/README.md"]


def test_only_designs_with_a_site_get_the_site_module(catalog: Catalog) -> None:
    data = design().model_dump(by_alias=True, mode="json")
    data["nodes"] = [n for n in data["nodes"] if n["id"] != "site"]
    data["edges"] = [e for e in data["edges"] if e["to"] != "site"]
    found = generate(ArchitectureIR.model_validate(data), catalog)
    assert not any(path.startswith("infra/modules/site/") for path in found)
