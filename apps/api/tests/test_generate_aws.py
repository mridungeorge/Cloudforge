"""AWS Terraform generation (brief section 8). Covers FR-13."""

import json
from pathlib import Path
from typing import Any

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.generate.aws import GenerationError, generate
from cloudforge.generate.hcl import Expr, to_hcl
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.validate import validate_graph

GOLDEN = Path(__file__).parent / "golden"
NAMES = sorted(p.stem for p in GOLDEN.glob("*.json"))


def golden(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((GOLDEN / f"{name}.json").read_text("utf-8"))
    return data


def files(doc: dict[str, Any], catalog: Catalog) -> dict[str, str]:
    return generate(ArchitectureIR.model_validate(doc), catalog)


def test_there_are_three_golden_designs() -> None:
    assert NAMES == ["container_platform", "serverless_api", "three_tier"]


@pytest.mark.parametrize("name", NAMES)
def test_golden_designs_are_valid_graphs(name: str, catalog: Catalog) -> None:
    assert validate_graph(ArchitectureIR.model_validate(golden(name)), catalog) == []


@pytest.mark.parametrize("name", NAMES)
def test_layout_and_determinism(name: str, catalog: Catalog) -> None:
    out = files(golden(name), catalog)
    assert out == files(golden(name), catalog)
    for path in (
        "infra/README.md",
        "infra/bootstrap/main.tf",
        "infra/envs/prod/backend.tf",
        "infra/envs/prod/main.tf",
        "infra/envs/prod/locals.tf",
        "infra/envs/prod/versions.tf",
        "infra/envs/prod/tests/plan.tftest.hcl",
        "infra/modules/security/main.tf",
        "infra/modules/observability/main.tf",
        "infra/.tflint.hcl",
    ):
        assert path in out
    assert "use_lockfile = true" in out["infra/envs/prod/backend.tf"]
    assert 'provisioner "' not in "".join(out.values())


def test_only_needed_modules_are_included(catalog: Catalog) -> None:
    out = files(golden("serverless_api"), catalog)
    assert "infra/modules/network/main.tf" not in out
    assert 'module "network"' not in out["infra/envs/prod/main.tf"]


def test_every_node_is_traceable(catalog: Catalog) -> None:
    doc = golden("three_tier")
    text = files(doc, catalog)["infra/envs/prod/locals.tf"]
    for node in doc["nodes"]:
        if node["kind"] not in {"firewall_rules", "network"}:
            assert f"# ir node: {node['id']}" in text, node["id"]


def test_prevent_destroy_only_in_prod(catalog: Catalog) -> None:
    doc = golden("three_tier")
    assert "prevent_destroy = true" in files(doc, catalog)["infra/modules/data/main.tf"]
    doc["project"]["environment"] = "dev"
    assert "prevent_destroy" not in files(doc, catalog)["infra/modules/data/main.tf"]


def test_user_text_cannot_inject_hcl(catalog: Catalog) -> None:
    doc = golden("three_tier")
    doc["project"]["owner"] = 'x" }\nresource "null_resource" "pwn" {} ${file("/etc/passwd")} %{if}'
    doc["project"]["name"] = 'n"}${file("/etc/passwd")}\nboom'
    doc["nodes"][0]["name"] = "evil\nresource {}"
    everything = "".join(files(doc, catalog).values())
    assert '\nresource "null_resource"' not in everything
    assert '$${file(\\"/etc/passwd\\")}' in everything
    assert "evil\nresource" not in everything
    assert 'default     = "n-file-etc-passwd' in everything


def test_to_hcl_escapes_templates() -> None:
    assert to_hcl('a ${b} %{c} "d"') == '"a $${b} %%{c} \\"d\\""'
    assert to_hcl("line\x00\x0cbreak\n") == '"linebreak\\n"'
    assert to_hcl({"a": [1, 2.5, True, None]}) == "{\n  a = [1, 2.5, true, null]\n}"
    assert to_hcl(Expr("module.x.y")) == "module.x.y"


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d["placement"].update(zones=1), "two zones"),
        (lambda d: d["nodes"].__getitem__(10).update(props={"vcpu": 96, "memory_gb": 768}), "size"),
        (
            lambda d: d["nodes"].__getitem__(10).update(overrides={"aws": {"instance_type": "x;"}}),
            "instance_type",
        ),
        (
            lambda d: d["nodes"].append({"id": "net2", "kind": "network", "name": "Two"}),
            "one network",
        ),
    ],
)
def test_unsupported_designs_fail_loudly(catalog: Catalog, mutate: Any, message: str) -> None:
    doc = golden("three_tier")
    mutate(doc)
    with pytest.raises(GenerationError, match=message):
        files(doc, catalog)


def test_invalid_design_is_refused(catalog: Catalog) -> None:
    doc = golden("three_tier")
    doc["edges"][0]["to"] = "db"
    with pytest.raises(GenerationError, match="private only"):
        files(doc, catalog)


def test_override_wins(catalog: Catalog) -> None:
    doc = golden("three_tier")
    doc["nodes"][10]["overrides"] = {"aws": {"instance_type": "m7i.4xlarge"}}
    assert '"m7i.4xlarge"' in files(doc, catalog)["infra/envs/prod/locals.tf"]


def test_workload_permissions_follow_edges(catalog: Catalog) -> None:
    text = files(golden("serverless_api"), catalog)["infra/envs/prod/locals.tf"]
    worker = text.split("# ir node: worker (identity)")[1].split("# ir node:")[0]
    assert "dynamodb:PutItem" in worker
    assert "sqs:ReceiveMessage" in worker
    assert "secretsmanager" not in worker
    assert '"*"' not in worker
