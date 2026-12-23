"""Parts of the Terraform generators that do not depend on the cloud."""

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.models import PROVIDER_SERVICE
from cloudforge.catalog.sizes import SizeError, instance_size
from cloudforge.generate.hcl import Expr, attributes, to_hcl
from cloudforge.ir.models import ArchitectureIR, Edge, Node
from cloudforge.ir.validate import validate_graph

# Brief section 8 pins the minor line with ~>. 1.11 is the oldest line that both Terraform and
# OpenTofu share the features we use, so both pass (DECISIONS.md 179).
TERRAFORM_VERSION = "~> 1.11"
REQUIRED_TAGS = ("project", "environment", "owner", "cost_center", "managed_by")
TFLINT_VERSION = "v0.66.0"
CHECKOV_VERSION = "3.4.14"


class GenerationError(Exception):
    """The design is valid but this generator cannot build it. The message names the node."""


@dataclass
class Map:
    """One local map: values by node id, each preceded by its traceability comment."""

    values: dict[str, Any] = field(default_factory=dict)
    comments: dict[str, str] = field(default_factory=dict)

    def add(self, key: str, value: Any, comment: str | None = None) -> None:
        self.values[key] = value
        self.comments[key] = comment or f"ir node: {key}"


def buildable(ir: ArchitectureIR) -> ArchitectureIR:
    """The design without provider services: nothing here can generate those, so they and their
    connections are left out of the code and listed in NOT_INCLUDED.md instead."""
    skipped = {n.id for n in ir.nodes if n.kind == PROVIDER_SERVICE}
    if not skipped:
        return ir
    return ir.model_copy(
        update={
            "nodes": [n for n in ir.nodes if n.id not in skipped],
            "edges": [e for e in ir.edges if e.from_ not in skipped and e.to not in skipped],
        }
    )


def not_included(ir: ArchitectureIR, catalog: Catalog, cloud: str) -> dict[str, str]:
    """The file that names every service the reader must create themselves."""
    skipped = [n for n in ir.nodes if n.kind == PROVIDER_SERVICE]
    if not skipped:
        return {}
    nodes = {n.id: n.name for n in ir.nodes}
    urls = {s.id: s.url for s in catalog.services[cloud].services}
    lines = [
        "# Not included in this export",
        "",
        "CloudForge drew these services but has no Terraform, price or SLA figure for them.",
        "Create them yourself, and add their cost and their connections.",
        "",
    ]
    for node in skipped:
        chosen = str(node.props.get(cloud) or "")
        lines.append(f"- {node.name}: {catalog.service_name(node.kind, node.props, cloud)}")
        if chosen:
            lines.append(f"  - Provider page: {urls[chosen]}")
        for e in ir.edges:
            if node.id in (e.from_, e.to):
                ends = f"{nodes.get(e.from_, e.from_)} to {nodes.get(e.to, e.to)}"
                lines.append(f"  - Connection: {ends}, {e.protocol} {e.port}, {e.exposure}")
    return {"NOT_INCLUDED.md": "\n".join(lines) + "\n"}


class Design:
    def __init__(self, ir: ArchitectureIR, catalog: Catalog) -> None:
        issues = validate_graph(ir, catalog)
        if issues:
            raise GenerationError("; ".join(i.message for i in issues))
        ir = buildable(ir)
        if not ir.nodes:
            raise GenerationError("the design has no component that CloudForge can export yet")
        self.ir = ir
        self.catalog = catalog
        self.nodes = {n.id: n for n in ir.nodes}

    def of(self, *kinds: str) -> list[Node]:
        return [n for n in self.ir.nodes if n.kind in kinds]

    def props(self, node: Node) -> dict[str, Any]:
        return self.catalog.resolve_props(node.kind, node.props)

    def out(self, node_id: str, *kinds: str) -> list[tuple[Edge, Node]]:
        return [
            (e, self.nodes[e.to])
            for e in self.ir.edges
            if e.from_ == node_id and (not kinds or self.nodes[e.to].kind in kinds)
        ]

    def into(self, node_id: str, *kinds: str) -> list[tuple[Edge, Node | None]]:
        found = []
        for e in self.ir.edges:
            source = self.nodes.get(e.from_)
            if e.to == node_id and (not kinds or (source.kind if source else e.from_) in kinds):
                found.append((e, source))
        return found

    def size(self, node: Node, ladder: str, vcpu: float, memory: float) -> str:
        try:
            region = self.catalog.regions[self.ir.placement.primary_region].aws
            return instance_size(self.catalog.root, node, ladder, vcpu, memory, region=region)
        except SizeError as error:
            raise GenerationError(str(error)) from error

    def subnets(self, node: Node) -> Expr:
        return Expr(f'module.network.subnet_ids["{node.parent}"]')


def slug(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return cleaned or "app"


def _stop(error: OSError) -> None:
    raise error


def template_files(folder: Path) -> list[Path]:
    """Every file under a template folder. Path.glob skips a folder it cannot read without a word,
    which would leave files out of an export; this raises instead.

    Sorted by parts, which compare case-sensitively everywhere: sorting Path objects ignores case
    on Windows only, so the same design would give a different bundle there."""
    found = [Path(at) / n for at, _, names in os.walk(folder, onerror=_stop) for n in names]
    return sorted(found, key=lambda p: p.parts)


PREFIX = 20  # characters every resource name may start with


def resource_prefix(project: str, environment: str) -> str:
    """What every resource name in one environment starts with.

    The end is cut off a long name. That can remove the environment, so ``bundle`` refuses a
    project whose environments would share a prefix (and with it names and Terraform state)."""
    return slug(f"{project}-{environment}")[:PREFIX].rstrip("-")


def module_call(name: str, args: dict[str, Any], extra: str = "") -> str:
    body = attributes([(k, to_hcl(v, 1)) for k, v in args.items()], 1)
    return f'module "{name}" {{\n  source = "../../modules/{name}"\n{extra}\n{body}\n}}\n'


def variable(name: str, kind: str, description: str, default: Any = ..., check: str = "") -> str:
    lines = [f'variable "{name}" {{', f"  type        = {kind}"]
    lines.append(f"  description = {to_hcl(description)}")
    if default is not ...:
        lines.append(f"  default     = {to_hcl(default, 1)}")
    return "\n".join(lines) + "\n" + check + "}\n"


def check(condition: str, message: str) -> str:
    """A validation block for `variable(..., check=...)`."""
    return (
        f"\n  validation {{\n    condition     = {condition}\n"
        f"    error_message = {to_hcl(message)}\n  }}\n"
    )


def allowed_regions(ir: ArchitectureIR, catalog: Catalog, cloud: str) -> list[str]:
    """The regions this design may use on one cloud: its primary region and any DR region. The
    placement is chosen to meet the residency requirement, so this is the residency allow-list."""
    ids = [ir.placement.primary_region]
    if ir.placement.dr_region:
        ids.append(ir.placement.dr_region)
    return [getattr(catalog.regions[i], cloud) for i in ids]


def region_variable(name: str, description: str, default: str, allowed: list[str]) -> str:
    listed = to_hcl(allowed)
    return variable(
        name,
        "string",
        description,
        default,
        check(
            f"contains({listed}, var.{name})", f"Data residency allows only {', '.join(allowed)}."
        ),
    )


def root_variables(
    name: str, environment: str, region_name: str, region_description: str, region: str,
    allowed: list[str], owner: str, tag_word: str,
) -> list[str]:  # fmt: skip
    """The variables every environment root starts with, each bounded where it can be."""
    return [
        variable(
            "name", "string", "Prefix for every resource name.", name,
            check('can(regex("^[a-z][a-z0-9-]{1,19}$", var.name))',
                  "Use 2 to 20 lowercase letters, digits or hyphens, starting with a letter."),
        ),
        variable(
            "environment", "string", "Environment name.", environment,
            check('can(regex("^[a-z][a-z0-9-]{1,15}$", var.environment))',
                  "Use 2 to 16 lowercase letters, digits or hyphens."),
        ),
        region_variable(region_name, region_description, region, allowed),
        variable(
            "owner", "string", f"Owner {tag_word}.", owner,
            check("length(var.owner) > 0", "Name an owner."),
        ),
        variable(
            "cost_center", "string", f"Cost centre {tag_word}.", "unassigned",
            check("length(var.cost_center) > 0", "Name a cost centre."),
        ),
    ]  # fmt: skip


def bootstrap_tags(project: str, environment: str, owner: str, key: str = "tags") -> str:
    """Tags for the bootstrap root, so the state store carries the same five as everything else."""
    return "\n".join(
        [
            variable("environment", "string", "Environment the state belongs to.", environment),
            variable("owner", "string", f"Owner {key[:-1]}.", owner),
            variable("cost_center", "string", f"Cost centre {key[:-1]}.", "unassigned"),
            "locals {",
            f"  {key} = {{",
            f"    project     = {to_hcl(project)}",
            "    environment = var.environment",
            "    owner       = var.owner",
            "    cost_center = var.cost_center",
            '    managed_by  = "terraform"',
            "  }",
            "}",
            "",
        ]
    )


def policy_data(
    allowed: list[str], residency: str | None, global_regions: tuple[str, ...] = ()
) -> str:
    """Data for the Conftest policies in packages/catalog/policies: what this design may use."""
    data = {
        "cloudforge": {
            "allowed_regions": allowed,
            "global_regions": list(global_regions),
            "residency": residency or "",
        }
    }
    return json.dumps(data, indent=2) + "\n"


def output(name: str, description: str, value: str) -> str:
    return (
        f'output "{name}" {{\n  description = {to_hcl(description)}\n  value       = {value}\n}}\n'
    )


PRECOMMIT = """repos:
  - repo: local
    hooks:
      - id: terraform-fmt
        name: terraform fmt
        entry: terraform fmt -recursive
        language: system
        pass_filenames: false
"""
GITIGNORE = "\n".join(
    [".terraform/", "*.tfstate", "*.tfstate.*", "*.tfplan", "tfplan", "terraform.tfvars", ""]
)


_LOGIN = {
    "aws": (
        "AWS_PLAN_ROLE_ARN",
        """      - uses: aws-actions/configure-aws-credentials@v5
        with:
          role-to-assume: ${{{{ vars.AWS_PLAN_ROLE_ARN }}}}
          aws-region: {region}
""",
        '-backend-config="bucket=${{{{ vars.TF_STATE_BUCKET }}}}" '
        '-backend-config="region={region}"',
    ),
    "azure": (
        "AZURE_CLIENT_ID",
        """      - uses: azure/login@v2
        with:
          client-id: ${{{{ vars.AZURE_CLIENT_ID }}}}
          tenant-id: ${{{{ vars.AZURE_TENANT_ID }}}}
          subscription-id: ${{{{ vars.AZURE_SUBSCRIPTION_ID }}}}
""",
        '-backend-config="resource_group_name=${{{{ vars.TF_STATE_RESOURCE_GROUP }}}}" '
        '-backend-config="storage_account_name=${{{{ vars.TF_STATE_ACCOUNT }}}}"',
    ),
    "gcp": (
        "GCP_WORKLOAD_IDENTITY_PROVIDER",
        """      - uses: google-github-actions/auth@v3
        with:
          workload_identity_provider: ${{{{ vars.GCP_WORKLOAD_IDENTITY_PROVIDER }}}}
          service_account: ${{{{ vars.GCP_PLAN_SERVICE_ACCOUNT }}}}
""",
        '-backend-config="bucket=${{{{ vars.TF_STATE_BUCKET }}}}"',
    ),
}


def ci_workflow(environment: str, cloud: str, region: str) -> str:
    """fmt, validate, tflint, checkov and test on every pull request, then a plan once the
    repository has short-lived credentials through OIDC (brief section 8)."""
    gate, login, backend = _LOGIN[cloud]
    login = login.format(region=region)
    backend = backend.format(region=region)
    root = f"envs/{environment}"
    return f"""name: terraform
on:
  pull_request:
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: hashicorp/setup-terraform@v4
      - run: terraform fmt -check -recursive
      - run: terraform -chdir={root} init -backend=false
      - run: terraform -chdir={root} validate
      - uses: terraform-linters/setup-tflint@v4
        with:
          tflint_version: {TFLINT_VERSION}
      - run: tflint --init --config="$PWD/.tflint.hcl"
      - run: tflint --recursive --config="$PWD/.tflint.hcl"
      - run: >-
          pipx run checkov=={CHECKOV_VERSION} --directory . --framework terraform
          --compact --quiet
      - run: terraform -chdir={root} test
  # Runs once the repository variable {gate} is set and the cloud trusts this repository through
  # OIDC. Store the filled terraform.tfvars as the TFVARS secret; nothing is applied here.
  plan:
    needs: check
    if: vars.{gate} != ''
    runs-on: ubuntu-latest
    permissions:
      contents: read
      id-token: write
    steps:
      - uses: actions/checkout@v7
      - uses: hashicorp/setup-terraform@v4
{login}      - run: printf '%s' "$TFVARS" > {root}/terraform.tfvars
        env:
          TFVARS: ${{{{ secrets.TFVARS }}}}
      - run: terraform -chdir={root} init -input=false {backend}
      - run: terraform -chdir={root} plan -input=false -lock=false -no-color
"""
