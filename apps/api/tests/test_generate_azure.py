"""Azure Terraform for the serverless design. Covers FR-13 (Azure)."""

import json
from pathlib import Path
from typing import Any

import pytest
from cloudforge.catalog.loader import Catalog, load_catalog
from cloudforge.generate.azure import generate
from cloudforge.generate.common import GenerationError
from cloudforge.ir.models import ArchitectureIR

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = Path(__file__).parent / "golden"
ENV = "infra/envs/prod"


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_catalog(ROOT / "packages" / "catalog")


def design(**changes: Any) -> ArchitectureIR:
    data = json.loads((GOLDEN / "serverless_api.json").read_text("utf-8"))
    data.update(changes)
    return ArchitectureIR.model_validate(data)


@pytest.fixture(scope="module")
def files(catalog: Catalog) -> dict[str, str]:
    return generate(design(), catalog)


def test_layout_follows_the_brief(files: dict[str, str]) -> None:
    for name in ("backend", "providers", "versions", "main", "variables", "outputs", "locals"):
        assert f"{ENV}/{name}.tf" in files
    assert "infra/bootstrap/main.tf" in files
    assert f"{ENV}/tests/plan.tftest.hcl" in files
    for module in ("security", "data", "compute", "edge", "observability"):
        assert f"infra/modules/{module}/main.tf" in files
    assert "infra/modules/network/main.tf" not in files  # the design has no network
    assert 'backend "azurerm"' in files[f"{ENV}/backend.tf"]
    assert '"hashicorp/azurerm"' in files[f"{ENV}/versions.tf"]


def test_output_is_deterministic(files: dict[str, str], catalog: Catalog) -> None:
    assert generate(design(), catalog) == files


def test_region_and_names_come_from_the_design(files: dict[str, str]) -> None:
    assert '"australiaeast"' in files[f"{ENV}/variables.tf"]
    assert '"orders-api-prod"' in files[f"{ENV}/variables.tf"]


def test_every_node_is_traceable(files: dict[str, str]) -> None:
    text = files[f"{ENV}/locals.tf"]
    for node in design().nodes:
        assert f"ir node: {node.id}" in text


def test_identities_get_only_what_their_edges_point_at(files: dict[str, str]) -> None:
    locals_text = files[f"{ENV}/locals.tf"]
    handler = locals_text.split("# ir node: handler (identity)")[1].split("# ir node:")[0]
    assert "Azure Service Bus Data Sender" in handler
    assert "Key Vault Secrets User" in handler
    assert "Azure Service Bus Data Receiver" not in handler
    worker = locals_text.split("# ir node: worker (identity)")[1].split("}\n\n")[0]
    assert "Azure Service Bus Data Receiver" in worker
    assert "Owner" not in locals_text and "Contributor" not in handler


def test_no_keys_or_secret_values_are_written(files: dict[str, str]) -> None:
    text = "\n".join(files.values())
    for banned in (
        "primary_key",
        "connection_string =",
        "client_secret",
        "administrator_password =",
    ):
        assert banned not in text


def test_user_text_cannot_inject_expressions(catalog: Catalog) -> None:
    ir = design(project={"name": "a${path.module}", "environment": "prod", "owner": "%{x}"})
    text = generate(ir, catalog)[f"{ENV}/locals.tf"]
    assert "$${path.module}" in text


def test_prod_state_is_protected(files: dict[str, str], catalog: Catalog) -> None:
    assert "prevent_destroy" in files["infra/modules/data/main.tf"]
    dev = design(project={"name": "orders-api", "environment": "dev", "owner": "t"})
    assert "prevent_destroy" not in generate(dev, catalog)["infra/modules/data/main.tf"]


def test_a_backup_shortfall_is_stated_not_hidden(files: dict[str, str]) -> None:
    # The design asks for 35 days; Cosmos DB continuous backup stops at 30.
    assert "Continuous30Days" in files[f"{ENV}/locals.tf"]
    assert "35 days" in files["infra/README.md"] and "30 days" in files["infra/README.md"]


def test_what_a_service_cannot_do_is_refused(catalog: Catalog) -> None:
    data = design().model_dump(by_alias=True, mode="json")
    next(n for n in data["nodes"] if n["id"] == "jobs")["props"] = {
        "visibility_timeout_seconds": 900
    }
    with pytest.raises(GenerationError, match="jobs"):
        generate(ArchitectureIR.model_validate(data), catalog)


def test_features_not_built_yet_are_refused_by_name(catalog: Catalog) -> None:
    ir = ArchitectureIR.model_validate_json(
        (GOLDEN.parent / "coverage" / "remaining_kinds.json").read_text("utf-8")
    )
    # An internal load balancer is one of them.
    with pytest.raises(GenerationError, match="alb"):
        generate(ir, catalog)


@pytest.fixture(scope="module")
def platform(catalog: Catalog) -> dict[str, str]:
    ir = ArchitectureIR.model_validate_json((GOLDEN / "container_platform.json").read_text("utf-8"))
    return generate(ir, catalog)


def test_a_network_design_gets_a_network_module(platform: dict[str, str]) -> None:
    assert "infra/modules/network/main.tf" in platform
    assert 'module "network"' in platform[f"{ENV}/main.tf"]


def test_firewall_rules_follow_the_edges(platform: dict[str, str]) -> None:
    locals_text = platform[f"{ENV}/locals.tf"]
    assert "ir edge: svc -> db" in locals_text
    assert "ir edge: alb -> svc" in locals_text
    assert "ir edge: db -> svc" not in locals_text


def test_the_database_password_never_reaches_state(platform: dict[str, str]) -> None:
    text = platform["infra/modules/data/main.tf"]
    assert 'ephemeral "random_password"' in text
    assert "administrator_password_wo " in text
    assert "value_wo " in text


def test_the_database_is_private(platform: dict[str, str]) -> None:
    text = platform["infra/modules/data/main.tf"]
    assert "delegated_subnet_id" in text


def test_every_platform_node_is_traceable(platform: dict[str, str]) -> None:
    locals_text = platform[f"{ENV}/locals.tf"]
    ir = json.loads((GOLDEN / "container_platform.json").read_text("utf-8"))
    for node in ir["nodes"]:
        assert f"ir node: {node['id']}" in locals_text, node["id"]


@pytest.fixture(scope="module")
def shop(catalog: Catalog) -> dict[str, str]:
    ir = ArchitectureIR.model_validate_json((GOLDEN / "three_tier.json").read_text("utf-8"))
    return generate(ir, catalog)


def test_a_cdn_backed_load_balancer_is_closed_to_everyone_else(shop: dict[str, str]) -> None:
    assert "AzureFrontDoor.Backend" in shop["infra/modules/network/main.tf"]
    assert "X-Azure-FDID" in shop["infra/modules/edge/main.tf"]
    assert "public_ingress = {}" in shop[f"{ENV}/locals.tf"]


def test_the_cdn_cannot_be_reached_around_its_firewall(shop: dict[str, str]) -> None:
    # The default azurefd.net name is not covered by the firewall policy, so it is not served.
    assert "link_to_default_domain          = false" in shop["infra/modules/edge/main.tf"]


def test_the_cache_has_no_public_access_or_keys(shop: dict[str, str]) -> None:
    text = shop["infra/modules/data/main.tf"]
    assert "access_keys_authentication_enabled = false" in text
    assert 'public_network_access     = "Disabled"' in text


def test_every_three_tier_node_is_traceable(shop: dict[str, str]) -> None:
    locals_text = shop[f"{ENV}/locals.tf"]
    ir = json.loads((GOLDEN / "three_tier.json").read_text("utf-8"))
    for node in ir["nodes"]:
        assert f"ir node: {node['id']}" in locals_text, node["id"]


# No public database endpoints (brief section 5): stores reached only from the network are private.
def with_table(*clients: str) -> ArchitectureIR:
    data = json.loads((GOLDEN / "three_tier.json").read_text("utf-8"))
    data["nodes"].append({"id": "carts", "kind": "nosql_database", "name": "Carts"})
    data["nodes"].append({"id": "jobs", "kind": "function", "name": "Jobs"})
    for client in clients:
        data["edges"].append({"from": client, "to": "carts", "protocol": "https", "port": 443})
    return ArchitectureIR.model_validate(data)


def entry(locals_text: str, key: str) -> str:
    start = locals_text.index(f"    {key} = {{")
    return locals_text[start : locals_text.index("}", start)]


def test_stores_reached_only_from_the_network_are_private(shop: dict[str, str]) -> None:
    locals_text = shop[f"{ENV}/locals.tf"]
    assert "private-endpoints = {" in locals_text  # its own subnet, not a delegated one
    assert "private                = true" in entry(locals_text, "assets")
    assert 'module.network.subnet_ids["private-endpoints"]' in shop[f"{ENV}/main.tf"]
    data = shop["infra/modules/data/main.tf"]
    assert "public_network_access_enabled   = !each.value.private" in data
    assert 'subresource_names              = ["blob"]' in data
    assert "privatelink.blob.core.windows.net" in data


def test_a_table_used_only_by_machines_is_private(catalog: Catalog) -> None:
    files = generate(with_table("web"), catalog)
    assert "private                = true" in entry(files[f"{ENV}/locals.tf"], "carts")
    assert "keeps its public endpoint" not in "".join(files.values())


def test_a_store_a_function_reaches_stays_public_and_says_why(catalog: Catalog) -> None:
    files = generate(with_table("web", "jobs"), catalog)
    assert "private                = false" in entry(files[f"{ENV}/locals.tf"], "carts")
    stated = "".join(files.values())
    assert "`carts` (Cosmos DB) keeps its public endpoint because `jobs` runs outside" in stated


def test_without_a_network_the_gap_is_stated(files: dict[str, str]) -> None:
    assert "keeps its public endpoint: the design has no network" in "".join(files.values())
    assert "private-endpoints" not in files[f"{ENV}/locals.tf"]
