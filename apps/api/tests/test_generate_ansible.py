"""Ansible projects for designs with virtual machines (brief section 9). Covers FR-14."""

import re
from pathlib import Path

import pytest
import yaml
from cloudforge.catalog.loader import Catalog, load_catalog
from cloudforge.generate.bundle import CLOUDS, build
from cloudforge.ir.models import ArchitectureIR

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = Path(__file__).parent / "golden"
INVENTORY = {"aws": "aws_ec2.yml", "azure": "azure_rm.yml", "gcp": "gcp_compute.yml"}
PLUGIN = {
    "aws": "amazon.aws.aws_ec2",
    "azure": "azure.azcollection.azure_rm",
    "gcp": "google.cloud.gcp_compute",
}


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_catalog(ROOT / "packages" / "catalog")


def named(name: str) -> ArchitectureIR:
    return ArchitectureIR.model_validate_json((GOLDEN / f"{name}.json").read_text("utf-8"))


def config(cloud: str, catalog: Catalog, name: str = "three_tier") -> dict[str, str]:
    files = build(cloud, named(name), catalog)
    return {k: v for k, v in files.items() if k.startswith("config/")}


@pytest.mark.parametrize("name", ["serverless_api", "container_platform"])
@pytest.mark.parametrize("cloud", CLOUDS)
def test_no_ansible_without_virtual_machines(cloud: str, name: str, catalog: Catalog) -> None:
    assert config(cloud, catalog, name) == {}


@pytest.mark.parametrize("cloud", CLOUDS)
def test_layout_and_dynamic_inventory(cloud: str, catalog: Catalog) -> None:
    files = config(cloud, catalog)
    for path in (
        "config/ansible.cfg",
        "config/requirements.yml",
        "config/inventories/prod/group_vars/all.yml",
        "config/inventories/prod/group_vars/role_web.yml",
        "config/playbooks/site.yml",
        "config/playbooks/baseline.yml",
        "config/playbooks/app.yml",
        "config/roles/baseline/tasks/main.yml",
        "config/roles/web/tasks/main.yml",
        "config/roles/web/handlers/main.yml",
        "config/roles/web/defaults/main.yml",
        "config/roles/web/meta/main.yml",
        "config/roles/web/meta/argument_specs.yml",
        "config/roles/web/README.md",
        "config/molecule/default/converge.yml",
        "config/.ansible-lint",
        "config/.yamllint",
    ):
        assert path in files, path
    inventory = yaml.safe_load(files[f"config/inventories/prod/{INVENTORY[cloud]}"])
    assert inventory["plugin"] == PLUGIN[cloud]
    assert any("role" in group["key"] for group in inventory["keyed_groups"])
    text = "\n".join(files.values())
    assert not re.search(r"\b10\.\d+\.\d+\.\d+\b(?!/)", text), "no static host addresses"


def test_collections_are_pinned(catalog: Catalog) -> None:
    for cloud in CLOUDS:
        wanted = yaml.safe_load(config(cloud, catalog)["config/requirements.yml"])
        for entry in wanted["collections"]:
            assert re.fullmatch(r"\d+\.\d+\.\d+", entry["version"]), entry


def test_role_variables_are_prefixed_and_declared(catalog: Catalog) -> None:
    files = config("aws", catalog)
    for role in ("baseline", "web"):
        defaults = yaml.safe_load(files[f"config/roles/{role}/defaults/main.yml"])
        specs = yaml.safe_load(files[f"config/roles/{role}/meta/argument_specs.yml"])
        assert all(key.startswith(f"{role}_") for key in defaults)
        assert set(specs["argument_specs"]["main"]["options"]) == set(defaults)


def test_tasks_are_named_qualified_and_hold_no_secrets(catalog: Catalog) -> None:
    for path, text in config("gcp", catalog).items():
        if not re.search(r"roles/\w+/(tasks|handlers)/main\.yml$", path):
            continue
        for task in yaml.safe_load(text):
            assert task.get("name"), path
            modules = [k for k in task if "." in k]
            assert len(modules) == 1, (path, task["name"])
            if modules[0] in ("ansible.builtin.command", "ansible.builtin.shell"):
                assert {"creates", "removes"} & set(task[modules[0]]), task["name"]
    everything = "\n".join(config("gcp", catalog).values())
    assert "BEGIN PRIVATE KEY" not in everything
    assert not re.search(r"^\s*\w*password:\s*\S", everything, re.M)


def test_the_app_role_answers_the_health_check(catalog: Catalog) -> None:
    files = config("aws", catalog)
    defaults = yaml.safe_load(files["config/roles/web/defaults/main.yml"])
    assert defaults["web_port"] == 443
    assert defaults["web_protocol"] == "https"
    assert defaults["web_health_path"] == "/"


def test_ssh_is_not_opened_to_the_internet(catalog: Catalog) -> None:
    for cloud in CLOUDS:
        group = yaml.safe_load(config(cloud, catalog)["config/inventories/prod/group_vars/all.yml"])
        assert "0.0.0.0/0" not in group.get("baseline_ssh_sources", [])
    gcp = build("gcp", named("three_tier"), catalog)
    assert "35.235.240.0/20" in gcp["infra/envs/prod/locals.tf"]  # Identity-Aware Proxy only


@pytest.mark.parametrize("cloud", CLOUDS)
def test_file_order_is_the_same_on_every_os(cloud: str, catalog: Catalog) -> None:
    """Files come out in case-sensitive order, so a bundle is identical on Windows and Linux."""
    names = [name for name in config(cloud, catalog) if name.startswith("config/roles/baseline/")]
    copied = [n for n in names if not n.startswith("config/roles/baseline/tasks/logs")]
    assert copied.index("config/roles/baseline/README.md") < copied.index(
        "config/roles/baseline/defaults/main.yml"
    )
