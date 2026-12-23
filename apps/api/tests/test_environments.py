"""One design, several environments over the same modules (Decision 246)."""

import json
import os
from pathlib import Path
from typing import Any

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.engines_api import environment_figures
from cloudforge.environments import environment_design
from cloudforge.generate.addons import TERRAFORM
from cloudforge.generate.bundle import build
from cloudforge.generate.common import GenerationError
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.ops import OpError, OpList, apply_ops
from cloudforge.ir.validate import validate_graph
from cloudforge.main import app
from fastapi.testclient import TestClient

GOLDEN = Path(__file__).parent / "golden"
CLOUDS = ("aws", "azure", "gcp")
TWO = [{"id": "staging", "size": "same"}, {"id": "dev", "size": "small"}]


def design(name: str = "three_tier", project: str | None = None, own: str = "prod",
           extras: list[dict[str, Any]] | None = None) -> ArchitectureIR:  # fmt: skip
    ir = json.loads((GOLDEN / f"{name}.json").read_text("utf-8"))
    ir["project"] |= {"environment": own} | ({"name": project} if project else {})
    ir["environments"] = TWO if extras is None else extras
    return ArchitectureIR.model_validate(ir)


@pytest.mark.parametrize("cloud", CLOUDS)
@pytest.mark.parametrize("name", ["three_tier", "container_platform", "serverless_api"])
def test_extra_environments_add_files_and_change_none_of_the_design(
    catalog: Catalog, name: str, cloud: str
) -> None:
    alone = build(cloud, design(name, extras=[]), catalog)
    files = build(cloud, design(name), catalog)
    touched = {n for n in alone if n.startswith(("infra/", "config/")) and files[n] != alone[n]}
    assert touched == {"infra/README.md"}
    for extra in ("staging", "dev"):
        assert f"infra/envs/{extra}/main.tf" in files
        flow = files[f"infra/.github/workflows/terraform-{extra}.yml"]
        assert f"envs/{extra}" in flow and "envs/prod" not in flow
        assert f"secrets.TFVARS_{extra.upper()} " in flow and "secrets.TFVARS " not in flow


@pytest.mark.parametrize("cloud", CLOUDS)
@pytest.mark.parametrize("project", ["shop", "customer-portal-website", "a" * 60])
def test_environments_never_share_names_or_state(
    catalog: Catalog, cloud: str, project: str
) -> None:
    files = build(cloud, design(project=project), catalog)
    envs = ("prod", "staging", "dev")
    assert len({files[f"infra/envs/{e}/backend.tf"] for e in envs}) == 3
    names = {
        next(x for x in files[f"infra/envs/{e}/terraform.tfvars.example"].splitlines()
             if x.startswith("name")) for e in envs
    }  # fmt: skip
    assert len(names) == 3


@pytest.mark.parametrize("cloud", CLOUDS)
def test_production_as_an_extra_environment_keeps_its_guard(catalog: Catalog, cloud: str) -> None:
    ir = design(own="dev", extras=[{"id": "prod", "size": "same"}])
    data = build(cloud, ir, catalog)["infra/modules/data/main.tf"]
    assert "prevent_destroy = true" in data
    assert (
        "prevent_destroy"
        not in build(cloud, design(own="dev", extras=[]), catalog)["infra/modules/data/main.tf"]
    )


def test_a_small_environment_has_one_copy_its_own_domain_and_costs_less(catalog: Catalog) -> None:
    ir = design()
    small = environment_design(ir, ir.environments[1], catalog)
    assert validate_graph(small, catalog) == []
    web = next(n for n in small.nodes if n.kind == "vm_group")
    assert web.props["min_instances"] == 1 and web.usage["avg_instances"] == 1
    assert not next(n for n in small.nodes if n.kind == "sql_database").props["multi_zone"]
    zone = next((n for n in small.nodes if n.kind == "dns_zone"), None)
    assert zone is None or zone.props["domain"].startswith("dev.")
    own, staging, dev = environment_figures(ir, catalog, "aws")
    assert own.monthly is not None and staging.monthly is not None and dev.monthly is not None
    assert staging.monthly == own.monthly > dev.monthly > 0


def test_a_repeated_environment_is_refused(catalog: Catalog) -> None:
    ops = OpList.validate_python(
        [{"op": "set_environments", "environments": [{"id": "prod", "size": "same"}]}]
    )
    with pytest.raises(OpError, match="'prod' is repeated"):
        apply_ops(design(extras=[]), ops, catalog)


@pytest.mark.parametrize("name", ["../x", "Dev", "a", "dev-1", "x" * 11, "dev\n"])
def test_an_environment_name_is_a_plain_word(name: str) -> None:
    """It becomes a folder, a workflow file and a secret's name in the export."""
    with pytest.raises(ValueError, match="environments"):
        design(extras=[{"id": name}])


def test_the_figures_route(catalog: Catalog) -> None:
    body = json.loads(design().model_dump_json(by_alias=True))
    rows = TestClient(app).post("/v1/engines/environments?cloud=gcp", json=body).json()
    assert all(r["monthly"] for r in rows)
    body["placement"]["primary_region"] = "sg_central"  # a region with no price book
    rows = TestClient(app).post("/v1/engines/environments?cloud=gcp", json=body).json()
    assert [r["id"] for r in rows] == ["prod", "staging", "dev"]
    assert all(r["monthly"] is None for r in rows)  # never a zero


def test_modules_that_differ_beyond_the_guard_are_refused(
    catalog: Catalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = TERRAFORM["aws"]

    def changed(ir: ArchitectureIR, found: Catalog) -> dict[str, str]:
        files = real(ir, found)
        if ir.project.environment != "prod":  # only the extra ones differ
            files |= {"infra/modules/data/main.tf": "# something else"}
        return files

    monkeypatch.setitem(TERRAFORM, "aws", changed)
    with pytest.raises(GenerationError, match="needs different modules"):
        build("aws", design(), catalog)


def test_an_unreadable_template_folder_stops_the_export(
    catalog: Catalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Path.glob skips it silently, and the export would lack those files."""
    real = os.scandir

    def failing(path: Any = ".") -> Any:
        if str(path).endswith("security"):
            raise OSError(12, "Cannot allocate memory")
        return real(path)

    monkeypatch.setattr(os, "scandir", failing)
    with pytest.raises(OSError, match="Cannot allocate memory"):
        build("aws", design(extras=[]), catalog)
