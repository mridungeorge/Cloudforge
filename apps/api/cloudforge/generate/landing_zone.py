"""An account, subscription or project for each environment, with guardrails (Decision 250).

A separate Terraform root, applied once by whoever runs the organization, because its rights are far
wider than an environment's. The resources are catalogue templates; this module writes only what the
design decides: the environments, the allowed regions, the variables to fill in and a mocked test.
"""

import json

from cloudforge.catalog.loader import Catalog
from cloudforge.generate.common import (
    REQUIRED_TAGS,
    TERRAFORM_VERSION,
    GenerationError,
    slug,
    template_files,
)
from cloudforge.generate.hcl import attributes, to_hcl
from cloudforge.ir.models import ArchitectureIR

ROOT = "infra/landing-zone"
_NAME = 14  # leaves room for "-environment-suffix" in a Google Cloud project id (30 characters)
PRODUCTION = {"prod", "production"}
_PROVIDERS = {"aws": ["aws"], "azure": ["azurerm"], "gcp": ["google", "random"]}
_VERSIONS = {"aws": "~> 6.0", "azurerm": "~> 5.0", "google": "~> 8.0", "random": "~> 3.0"}
_PLACE = {"aws": "account", "azure": "subscription", "gcp": "project"}


def _names(ir: ArchitectureIR) -> list[str]:
    return [ir.project.environment, *(e.id for e in ir.environments)]


def _versions(cloud: str) -> str:
    body = "\n".join(
        f'    {p} = {{\n      source  = "hashicorp/{p}"\n      version = "{_VERSIONS[p]}"\n    }}'
        for p in _PROVIDERS[cloud]
    )
    return (
        f'terraform {{\n  required_version = "{TERRAFORM_VERSION}"\n\n'
        f"  required_providers {{\n{body}\n  }}\n}}\n"
    )


def _provider(cloud: str) -> str:
    if cloud == "aws":
        return (
            'provider "aws" {\n  region = var.region\n\n'
            "  default_tags {\n    tags = local.tags\n  }\n}\n"
        )
    if cloud == "azure":
        return (
            'provider "azurerm" {\n  features {}\n\n'
            "  subscription_id = var.admin_subscription_id\n}\n"
        )
    return (
        'provider "google" {\n  project               = var.admin_project_id\n'
        "  billing_project       = var.admin_project_id\n  user_project_override = true\n"
        "  default_labels        = local.labels\n}\n"
    )


def _locals(ir: ArchitectureIR, cloud: str, regions: list[str]) -> str:
    environments = {
        name: {"class": "production" if name in PRODUCTION else "other"} for name in _names(ir)
    }
    tags = dict.fromkeys(REQUIRED_TAGS, "")
    tags |= {
        "project": slug(ir.project.name),
        "environment": "shared",
        "owner": slug(ir.project.owner),
        "cost_center": "unassigned",
        "managed_by": "terraform",
    }
    values = {
        "environments": environments,
        "allowed_locations" if cloud == "azure" else "allowed_regions": regions,
    }
    if cloud != "azure":  # management groups and their policies carry no tags
        values["labels" if cloud == "gcp" else "tags"] = tags
    return "locals {\n" + "\n".join(f"  {k} = {to_hcl(v, 1)}\n" for k, v in values.items()) + "}\n"


def _inputs(ir: ArchitectureIR, cloud: str, name: str, region: str) -> tuple[dict, dict]:  # type: ignore[type-arg]
    """What the reader fills in, and stand-ins for the mocked test."""
    names = _names(ir)
    if cloud == "aws":
        return (
            {"name": name, "region": region,
             "account_emails": {n: f"aws+{name}-{n}@example.com" for n in names}},
        ) * 2  # fmt: skip
    if cloud == "azure":
        ids = {n: f"00000000-0000-0000-0000-{i:012d}" for i, n in enumerate(names, start=1)}
        return (
            {"name": name, "admin_subscription_id": "SUBSCRIPTION_ID",
             "subscription_ids": dict.fromkeys(names, "SUBSCRIPTION_ID")},
            {"name": name, "admin_subscription_id": ids[names[0]], "subscription_ids": ids},
        )  # fmt: skip
    return (
        {"name": name, "admin_project_id": "PROJECT_ID", "parent": "organizations/NUMBER",
         "billing_account": "000000-000000-000000"},
        {"name": name, "admin_project_id": "example-admin", "parent": "organizations/123456789012",
         "billing_account": "000000-000000-000000"},
    )  # fmt: skip


_MOCKS = {
    "aws": """mock_provider "aws" {
  mock_data "aws_organizations_organization" {
    defaults = {
      enabled_policy_types = ["SERVICE_CONTROL_POLICY"]
      roots                = [{ arn = "", id = "r-abcd", name = "Root", policy_types = [] }]
    }
  }

  mock_data "aws_partition" {
    defaults = {
      partition = "aws"
    }
  }
}
""",
    "azure": """mock_provider "azurerm" {
  mock_data "azurerm_policy_definition" {
    defaults = {
      id = "/providers/Microsoft.Authorization/policyDefinitions/mocked"
    }
  }
}
""",
    "gcp": """mock_provider "google" {}

mock_provider "random" {}
""",
}
_PLACES = {
    "aws": "aws_organizations_account.environment",
    "azure": "azurerm_management_group_subscription_association.environment",
    "gcp": "google_project.environment",
}


def _assert(condition: str, message: str) -> str:
    return (
        f"\n  assert {{\n    condition     = {condition}\n"
        f"    error_message = {to_hcl(message)}\n  }}\n"
    )


def _test(ir: ArchitectureIR, cloud: str, inputs: dict[str, object]) -> str:
    count = len(_names(ir))
    place = _PLACE[cloud]
    checks = _assert(f"length({_PLACES[cloud]}) == {count}", f"expected {count} {place}s")
    if cloud == "aws":
        checks += _assert(
            "length(aws_organizations_policy.baseline.content) <= 5120",
            "AWS refuses a service control policy over 5120 characters",
        )
    values = attributes([(k, to_hcl(v, 2)) for k, v in inputs.items()], 2)
    return (
        f'{_MOCKS[cloud]}\nrun "one_{place}_for_each_environment" {{\n  command = plan\n\n'
        f"  variables {{\n{values}\n  }}\n{checks}}}\n"
    )


_STEPS = {
    "aws": """\
Before you start: use the organization's management account, and turn on service control
policies under AWS Organizations, Policies. Each account needs an email address nobody has used
with AWS.""",
    "azure": """\
Before you start: create the subscriptions with your billing agreement, and use an account that
may create management groups (Management Group Contributor on the tenant root group).""",
    "gcp": """\
Before you start: you need Folder Creator, Project Creator and Organization Policy Administrator
on the parent, and Billing Account User on the billing account.""",
}
_AFTER = {
    "aws": """\
Put each id from `account_ids` in `account_id` of that environment's `terraform.tfvars`: a plan
against any other account then stops. Work in an environment by assuming its role from
`admin_role_arns`, and run `bootstrap` once in each account.""",
    "azure": """\
Each environment already takes a `subscription_id`: give it its own. Run `bootstrap` once in
each subscription.""",
    "gcp": """\
Put each id from `project_ids` in `project_id` of that environment's `terraform.tfvars`, and run
`bootstrap` once in each project.""",
}
_RULES = {
    "aws": """\
- Resources can be created only in {regions}. Services without a region are exempt.
- An account cannot leave the organization, and its root user can do nothing.
- In production, the audit trail cannot be stopped or deleted.""",
    "azure": """\
- Resources and resource groups can be created only in {regions}.
- Storage that allows plain HTTP or public access is reported.""",
    "gcp": """\
- Resources can be created only in {regions}, or in "global", where log buckets are.
- Every project records who read and changed what. These logs are charged by volume.
- No service account keys, no public storage buckets and no default network.""",
}


def _readme(ir: ArchitectureIR, cloud: str, regions: list[str]) -> str:
    place = _PLACE[cloud]
    return f"""# Landing zone

One {place} for each environment ({", ".join(f"`{n}`" for n in _names(ir))}), so a mistake, a stolen
credential or a cost in one cannot reach another. Applied once, before the environments, by whoever
runs the organization.

{_STEPS[cloud]}

1. Copy `terraform.tfvars.example` to `terraform.tfvars` and fill it in.
2. `terraform init` with the same `-backend-config` values as an environment.
3. `terraform plan -out tfplan`. Read every line: these rules bind everyone below them.
4. `terraform apply tfplan`.

{_AFTER[cloud]}

## Guardrails

{_RULES[cloud].format(regions=", ".join(f"`{r}`" for r in regions))}

Try a change to these rules on a test environment first. This root has been planned against mocked
providers only, never applied to a real organization.

## Not included

Central log storage, staff sign-in, network hubs and budgets for the whole organization.
"""


def add(files: dict[str, str], ir: ArchitectureIR, catalog: Catalog, cloud: str) -> dict[str, str]:
    if not ir.landing_zone:
        return files
    policy = json.loads(files["infra/policy/data.json"])["cloudforge"]
    region = policy["allowed_regions"][0]
    regions = [*policy["allowed_regions"], *policy["global_regions"]]
    if cloud == "azure" and "static_site_location" in files.get(
        f"infra/envs/{ir.project.environment}/variables.tf", ""
    ):
        regions.append("eastasia")  # Static Web Apps has no Australian region (generate/azure.py)
    name = slug(ir.project.name)[:_NAME].rstrip("-")
    name = name if len(name) > 2 else f"{name}-app"
    example, stand_ins = _inputs(ir, cloud, name, region)
    own = ir.project.environment
    backend = files[f"infra/envs/{own}/backend.tf"]
    key = next(p for p in backend.split('"') if p.endswith(("/terraform.tfstate", "/terraform")))
    moved = backend.replace(key, f"{name}-landing-zone/{key.rsplit('/', 1)[1]}")
    if moved == backend:
        raise GenerationError("the landing zone would share an environment's Terraform state")

    result = dict(files)
    for path in template_files(catalog.root / "templates" / cloud / "landing-zone"):
        result[f"{ROOT}/{path.name}"] = path.read_text("utf-8")
    result |= {
        f"{ROOT}/versions.tf": _versions(cloud),
        f"{ROOT}/providers.tf": _provider(cloud),
        f"{ROOT}/backend.tf": moved,
        f"{ROOT}/locals.tf": _locals(ir, cloud, regions),
        f"{ROOT}/terraform.tfvars.example": attributes(
            [(k, to_hcl(v)) for k, v in example.items()], 0
        )
        + "\n",
        f"{ROOT}/tests/plan.tftest.hcl": _test(ir, cloud, stand_ins),
        f"{ROOT}/README.md": _readme(ir, cloud, regions),
    }
    if cloud == "aws":
        guard = catalog.root / "templates" / "aws" / "account-guard" / "account.tf"
        for environment in _names(ir):
            result[f"infra/envs/{environment}/account.tf"] = guard.read_text("utf-8")
            result[f"infra/envs/{environment}/terraform.tfvars.example"] += (
                '# account_id = "from the landing zone\'s account_ids output"\n'
            )
    result["infra/README.md"] = (
        result["infra/README.md"].rstrip("\n")
        + f"\n\n## Landing zone\n\nApply `landing-zone/` first: it gives each environment its own "
        f"{_PLACE[cloud]} and sets the guardrails. See `landing-zone/README.md`.\n"
    )
    return result
