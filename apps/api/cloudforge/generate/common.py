"""Parts of the Terraform generators that do not depend on the cloud."""

import re
from dataclasses import dataclass, field
from typing import Any

from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.sizes import SizeError, instance_size
from cloudforge.generate.hcl import Expr, attributes, to_hcl
from cloudforge.ir.models import ArchitectureIR, Edge, Node
from cloudforge.ir.validate import validate_graph

TERRAFORM_VERSION = ">= 1.11.0, < 2.0.0"  # satisfies both Terraform and OpenTofu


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


class Design:
    def __init__(self, ir: ArchitectureIR, catalog: Catalog) -> None:
        issues = validate_graph(ir, catalog)
        if issues:
            raise GenerationError("; ".join(i.message for i in issues))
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
            return instance_size(self.catalog.root, node, ladder, vcpu, memory)
        except SizeError as error:
            raise GenerationError(str(error)) from error

    def subnets(self, node: Node) -> Expr:
        return Expr(f'module.network.subnet_ids["{node.parent}"]')


def slug(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return cleaned or "app"


def module_call(name: str, args: dict[str, Any], extra: str = "") -> str:
    body = attributes([(k, to_hcl(v, 1)) for k, v in args.items()], 1)
    return f'module "{name}" {{\n  source = "../../modules/{name}"\n{extra}\n{body}\n}}\n'


def variable(name: str, kind: str, description: str, default: Any = ..., check: str = "") -> str:
    lines = [f'variable "{name}" {{', f"  type        = {kind}"]
    lines.append(f"  description = {to_hcl(description)}")
    if default is not ...:
        lines.append(f"  default     = {to_hcl(default, 1)}")
    return "\n".join(lines) + "\n" + check + "}\n"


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


def ci_workflow(environment: str) -> str:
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
      - uses: hashicorp/setup-terraform@v3
      - run: terraform fmt -check -recursive
      - run: terraform -chdir=envs/{environment} init -backend=false
      - run: terraform -chdir=envs/{environment} validate
      - run: terraform -chdir=envs/{environment} test
  # Add a plan job once the repository has short-lived cloud credentials through OIDC.
"""
