"""Single VM, Kubernetes and static site on Azure (FR-13)."""

import re
from pathlib import Path

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.generate.ansible import generate as ansible
from cloudforge.generate.azure import generate
from cloudforge.generate.common import GenerationError
from cloudforge.ir.models import ArchitectureIR

DESIGN = Path(__file__).parent / "azure" / "azure_extras.json"
LOCALS = "infra/envs/dev/locals.tf"
MAIN = "infra/envs/dev/main.tf"


def design() -> ArchitectureIR:
    return ArchitectureIR.model_validate_json(DESIGN.read_text("utf-8"))


@pytest.fixture
def files(catalog: Catalog) -> dict[str, str]:
    return generate(design(), catalog)


def test_each_node_is_built_and_traceable(files: dict[str, str]) -> None:
    for node in ("box", "cluster", "site"):
        assert f"# ir node: {node}" in files[LOCALS]
    assert "vms = {" in files[LOCALS] and "clusters = {" in files[LOCALS]
    compute = files["infra/modules/compute/main.tf"]
    assert 'resource "azurerm_linux_virtual_machine" "this"' in compute
    assert 'resource "azurerm_kubernetes_cluster" "this"' in compute
    assert 'resource "azurerm_static_web_app" "this"' in files["infra/modules/edge/main.tf"]


def test_the_cluster_is_private_and_scales_as_designed(files: dict[str, str]) -> None:
    compute = files["infra/modules/compute/main.tf"]
    assert "private_cluster_enabled" in compute and "local_account_disabled" in compute
    assert "min_count" in compute and "max_count" in compute
    assert re.search(r'version\s*=\s*"1\.35"', files[LOCALS])


def test_what_the_design_cannot_have_is_stated(files: dict[str, str]) -> None:
    readme = files["infra/README.md"]
    assert "`site`" in readme and "outside Australia" in readme
    assert "`cluster`" in readme and "federated" in readme


def test_single_vms_are_in_the_ansible_inventory(catalog: Catalog) -> None:
    found = ansible(design(), catalog, "azure")
    inventory = found["config/inventories/dev/azure_rm.yml"]
    assert "include_vm_resource_groups" in inventory


def test_a_load_balancer_in_front_of_a_single_vm_is_refused(catalog: Catalog) -> None:
    data = design().model_dump(by_alias=True, mode="json")
    data["nodes"].append({"id": "alb", "kind": "load_balancer_http", "name": "LB", "parent": "app"})
    data["edges"] += [
        {"from": "internet", "to": "alb", "protocol": "https", "port": 443, "exposure": "public"},
        {"from": "alb", "to": "box", "protocol": "http", "port": 8080},
    ]
    with pytest.raises(GenerationError, match="alb"):
        generate(ArchitectureIR.model_validate(data), catalog)
