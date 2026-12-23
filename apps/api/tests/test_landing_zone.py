"""An account, subscription or project for each environment, with guardrails (Decision 250)."""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.environments import environment_design
from cloudforge.generate.bundle import build
from cloudforge.ir.models import ArchitectureIR

GOLDEN = Path(__file__).parent / "golden" / "three_tier.json"
CLOUDS = ("aws", "azure", "gcp")
ZONE = "infra/landing-zone"


def design(on: bool = True, **project: str) -> ArchitectureIR:
    ir: dict[str, Any] = json.loads(GOLDEN.read_text("utf-8"))
    ir["project"] |= project
    ir["environments"] = [{"id": "dev", "size": "small"}]
    ir["landing_zone"] = on
    return ArchitectureIR.model_validate(ir)


@pytest.mark.parametrize("cloud", CLOUDS)
def test_it_is_added_only_when_asked_for(catalog: Catalog, cloud: str) -> None:
    off, on = build(cloud, design(False), catalog), build(cloud, design(), catalog)
    assert not [n for n in off if n.startswith(ZONE)]
    changed = {n for n in off if n.startswith("infra/") and on[n] != off[n]}
    allowed = {"infra/README.md"}
    if cloud == "aws":  # the account number to fill in
        allowed |= {f"infra/envs/{e}/terraform.tfvars.example" for e in ("prod", "dev")}
    assert changed == allowed


@pytest.mark.parametrize("cloud", CLOUDS)
def test_the_guardrails_allow_what_the_design_uses(catalog: Catalog, cloud: str) -> None:
    files = build(cloud, design(), catalog)
    policy = json.loads(files["infra/policy/data.json"])["cloudforge"]
    decided = files[f"{ZONE}/locals.tf"]
    for region in [*policy["allowed_regions"], *policy["global_regions"]]:
        assert f'"{region}"' in decided
    assert re.search(r'prod = \{\s+class = "production"', decided)
    assert re.search(r'dev = \{\s+class = "other"', decided)


@pytest.mark.parametrize("cloud", CLOUDS)
@pytest.mark.parametrize("name", ["x", "shop-web", "customer portal website for clinics"])
def test_its_state_is_its_own_and_names_fit(catalog: Catalog, cloud: str, name: str) -> None:
    files = build(cloud, design(name=name), catalog)
    states = [files[n] for n in files if n.endswith("/backend.tf")]
    assert len(states) == len(set(states)) == 3
    found = re.search(r'^name\s+= "([^"]+)"', files[f"{ZONE}/terraform.tfvars.example"], re.M)
    assert found is not None
    # A Google Cloud project id is "name-environment-suffix" and at most 30 characters.
    assert 3 <= len(found[1]) <= 14


def test_each_aws_environment_refuses_another_account(catalog: Catalog) -> None:
    files = build("aws", design(), catalog)
    for environment in ("prod", "dev"):
        assert "right_account" in files[f"infra/envs/{environment}/account.tf"]
    assert "infra/envs/prod/account.tf" not in build("aws", design(False), catalog)


def test_an_environment_does_not_ask_for_a_landing_zone_of_its_own(catalog: Catalog) -> None:
    ir = design()
    assert not environment_design(ir, ir.environments[0], catalog).landing_zone
