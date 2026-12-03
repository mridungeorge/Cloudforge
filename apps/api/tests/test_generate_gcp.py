"""Google Cloud Terraform for the serverless design. Covers FR-13 (Google Cloud)."""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from cloudforge.catalog.loader import Catalog, load_catalog
from cloudforge.generate.common import GenerationError
from cloudforge.generate.gcp import generate
from cloudforge.ir.models import ArchitectureIR

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = Path(__file__).parent / "golden"
ENV = "infra/envs/prod"


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_catalog(ROOT / "packages" / "catalog")


def raw() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((GOLDEN / "serverless_api.json").read_text("utf-8"))
    return data


def design(**changes: Any) -> ArchitectureIR:
    return ArchitectureIR.model_validate(raw() | changes)


def with_props(node_id: str, **props: Any) -> ArchitectureIR:
    nodes = raw()["nodes"]
    for node in nodes:
        if node["id"] == node_id:
            node["props"] = node.get("props", {}) | props
    return design(nodes=nodes)


@pytest.fixture(scope="module")
def files(catalog: Catalog) -> dict[str, str]:
    return generate(design(), catalog)


def block(text: str, comment: str) -> str:
    """The text from a traceability comment to the next one."""
    return text.split(comment)[1].split("# ir ")[0]


def test_layout_follows_the_brief(files: dict[str, str]) -> None:
    for name in ("backend", "providers", "versions", "main", "variables", "outputs", "locals"):
        assert f"{ENV}/{name}.tf" in files
    for name in ("main", "variables", "outputs", "versions"):
        assert f"infra/bootstrap/{name}.tf" in files
    assert f"{ENV}/tests/plan.tftest.hcl" in files
    for module in ("security", "data", "compute", "edge", "observability"):
        for name in ("main.tf", "variables.tf", "outputs.tf", "versions.tf", "README.md"):
            assert f"infra/modules/{module}/{name}" in files, (module, name)
    assert 'backend "gcs"' in files[f"{ENV}/backend.tf"]
    versions = files[f"{ENV}/versions.tf"]
    assert '"hashicorp/google"' in versions and '"hashicorp/google-beta"' in versions


def test_output_is_deterministic(files: dict[str, str], catalog: Catalog) -> None:
    assert generate(design(), catalog) == files


def test_region_and_names_come_from_the_design(files: dict[str, str]) -> None:
    assert '"australia-southeast1"' in files[f"{ENV}/variables.tf"]
    assert '"orders-api-prod"' in files[f"{ENV}/variables.tf"]
    assert 'variable "project_id"' in files[f"{ENV}/variables.tf"]


def test_every_node_is_traceable(files: dict[str, str]) -> None:
    text = files[f"{ENV}/locals.tf"]
    for node in design().nodes:
        assert f"ir node: {node.id}" in text


def test_access_follows_the_edges(files: dict[str, str]) -> None:
    text = files[f"{ENV}/locals.tf"]
    assert '"handler.orders"' in text and '"worker.orders"' in text  # database users
    assert '"handler.jobs"' in text and '"worker.jobs"' not in text  # only the sender publishes
    assert '"handler.config"' in text and '"worker.config"' not in text


def test_only_drawn_callers_may_invoke_a_function(files: dict[str, str]) -> None:
    text = files[f"{ENV}/locals.tf"]
    assert '"api.handler"' in text and '"jobs.worker"' in text
    assert "allUsers" not in "\n".join(files.values())
    assert "allAuthenticatedUsers" not in "\n".join(files.values())


def test_no_keys_or_secret_values_are_written(files: dict[str, str]) -> None:
    text = "\n".join(files.values())
    for banned in (
        "google_service_account_key",
        "roles/owner",
        "roles/editor",
        "private_key",
    ):
        assert banned not in text


def test_queue_settings_come_from_the_design(files: dict[str, str]) -> None:
    queue = block(files[f"{ENV}/locals.tf"], "# ir node: jobs\n")
    assert "ack_deadline_seconds" in queue and "= 180" in queue
    assert "max_delivery_attempts = 5" in queue


@pytest.mark.parametrize(
    ("props", "message"),
    [
        ({"visibility_timeout_seconds": 3600}, "600"),
        ({"max_receive_count": 1}, "5 to 100"),
    ],
)
def test_queue_limits_are_not_silently_changed(
    catalog: Catalog, props: dict[str, Any], message: str
) -> None:
    with pytest.raises(GenerationError, match=message):
        generate(with_props("jobs", **props), catalog)


def test_backups_are_scheduled_and_gaps_are_stated(files: dict[str, str]) -> None:
    table = block(files[f"{ENV}/locals.tf"], "# ir node: orders\n")
    assert "point_in_time_recovery = true" in table
    assert "backup_retention_days" in table
    readme = files["infra/README.md"]
    assert "partition key" in readme.lower()
    assert "rate limit" in readme.lower()


def test_second_region_states_where_the_gateway_goes(catalog: Catalog) -> None:
    ir = design(placement={"primary_region": "au_southeast", "zones": 2})
    files = generate(ir, catalog)
    variables = files[f"{ENV}/variables.tf"]
    assert '"australia-southeast2"' in variables
    assert "gateway" in variables and '"australia-southeast1"' in variables
    assert "australia-southeast1" in files["infra/README.md"]


def named(name: str) -> ArchitectureIR:
    return ArchitectureIR.model_validate_json((GOLDEN / f"{name}.json").read_text("utf-8"))


@pytest.fixture(scope="module")
def containers(catalog: Catalog) -> dict[str, str]:
    return generate(named("container_platform"), catalog)


@pytest.fixture(scope="module")
def three(catalog: Catalog) -> dict[str, str]:
    return generate(named("three_tier"), catalog)


@pytest.mark.parametrize("design_name", ["container_platform", "three_tier"])
def test_golden_designs_trace_every_node(catalog: Catalog, design_name: str) -> None:
    ir = named(design_name)
    text = generate(ir, catalog)[f"{ENV}/locals.tf"]
    for node in ir.nodes:
        assert f"ir node: {node.id}" in text, node.id


@pytest.mark.parametrize("design_name", ["container_platform", "three_tier"])
def test_hard_rules_hold(catalog: Catalog, design_name: str) -> None:
    files = generate(named(design_name), catalog)
    text = "\n".join(files.values())
    assert "allUsers" not in text
    assert "google_service_account_key" not in text
    assert "0.0.0.0/0" not in files[f"{ENV}/locals.tf"]
    assert "ipv4_enabled    = false" in files["infra/modules/database/main.tf"]
    # Passwords only travel through write-only arguments.
    database = files["infra/modules/database/main.tf"]
    assert "password_wo" in database and "secret_data_wo" in database
    assert not re.search(r"^\s*(password|secret_data|root_password)\s*=", database, re.M)


def test_container_service_settings(containers: dict[str, str]) -> None:
    locals_text = containers[f"{ENV}/locals.tf"]
    service = block(locals_text, "# ir node: svc\n")
    assert "behind_load_balancer = true" in service
    assert "cpu" in service and "max_instances" in service
    assert 'variable "images"' in containers[f"{ENV}/variables.tf"]


def test_database_size_and_engine(containers: dict[str, str], three: dict[str, str]) -> None:
    mysql = block(containers[f"{ENV}/locals.tf"], "# ir node: db\n")
    assert '"MYSQL_8_4"' in mysql and '"db-custom-2-8192"' in mysql
    postgres = block(three[f"{ENV}/locals.tf"], "# ir node: db\n")
    assert '"POSTGRES_17"' in postgres
    assert "retained_backups       = 35" in postgres  # from the backup policy


def test_queue_fed_by_a_topic_subscribes_to_it(containers: dict[str, str]) -> None:
    queue = block(containers[f"{ENV}/locals.tf"], "# ir node: audit_queue\n")
    assert '"events"' in queue


def test_virtual_machines_are_private_and_zonal(three: dict[str, str]) -> None:
    group = block(three[f"{ENV}/locals.tf"], "# ir node: web\n")
    assert '"e2-medium"' in group
    assert '"australia-southeast1-c"' in group
    assert "access_config" not in three["infra/modules/compute/main.tf"]


def test_waf_rate_limit_and_cdn(three: dict[str, str]) -> None:
    balancer = block(three[f"{ENV}/locals.tf"], "# ir node: alb\n")
    assert "rate_limit_per_5_min = 2000" in balancer
    assert "cache_seconds" in balancer
    assert "cache hits" in three["infra/README.md"]


def test_managed_dns_supplies_the_domain(three: dict[str, str], containers: dict[str, str]) -> None:
    assert '"shop.example.com"' in three[f"{ENV}/variables.tf"]
    variables = containers[f"{ENV}/variables.tf"]
    assert 'variable "domain_name"' in variables


def test_module_providers_are_declared_at_the_root(containers: dict[str, str]) -> None:
    root = containers[f"{ENV}/versions.tf"]
    for path, text in containers.items():
        if path.startswith("infra/modules/") and path.endswith("versions.tf"):
            for source in re.findall(r'source\s+= "([^"]+)"', text):
                assert source in root, f"{path}: {source}"


def test_features_not_built_yet_are_named(catalog: Catalog) -> None:
    ir = design(
        nodes=[
            {"id": "net", "kind": "network", "name": "Net"},
            {"id": "app", "kind": "subnet_tier", "name": "App", "parent": "net"},
            {"id": "web", "kind": "vm_group", "name": "Web", "parent": "app"},
        ],
        edges=[],
    )
    with pytest.raises(GenerationError, match="without a load balancer"):
        generate(ir, catalog)


def test_database_logging_flags_are_set(containers: dict[str, str]) -> None:
    """Checkov cannot read these through the expression that sets them, so they are checked here."""
    database = containers["infra/modules/database/main.tf"]
    for flag in ("log_checkpoints", "log_connections", "log_disconnections", "log_lock_waits"):
        assert re.search(rf'{flag}\s+= "on"', database), flag
    assert re.search(r'skip_show_database\s+= "on"', database)
    assert re.search(r'local_infile\s+= "off"', database)
    assert "binary_log_enabled             = startswith" in database


def test_generated_passwords_meet_the_complexity_policy(containers: dict[str, str]) -> None:
    """Upper, lower, digit and a symbol are guaranteed by the fixed prefix."""
    database = containers["infra/modules/database/main.tf"]
    prefixes = re.findall(r'"([^"$]*)\$\{ephemeral\.random_password', database)
    assert len(prefixes) == 2
    for prefix in prefixes:
        assert re.search("[A-Z]", prefix) and re.search("[a-z]", prefix)
        assert re.search("[0-9]", prefix) and re.search("[^A-Za-z0-9]", prefix)
