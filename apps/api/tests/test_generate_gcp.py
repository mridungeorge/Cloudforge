"""Google Cloud Terraform for the serverless design. Covers FR-12 and FR-13 (Google, in part)."""

import json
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
    return json.loads((GOLDEN / "serverless_api.json").read_text("utf-8"))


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
    assert "infra/bootstrap/main.tf" in files
    assert f"{ENV}/tests/plan.tftest.hcl" in files
    for module in ("security", "data", "compute", "edge", "observability"):
        assert f"infra/modules/{module}/main.tf" in files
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
        "google_secret_manager_secret_version",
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


def test_kinds_not_built_yet_are_named(catalog: Catalog) -> None:
    ir = ArchitectureIR.model_validate_json((GOLDEN / "three_tier.json").read_text("utf-8"))
    with pytest.raises(GenerationError, match="not built for Google Cloud yet"):
        generate(ir, catalog)
