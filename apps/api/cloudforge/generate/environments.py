"""The Terraform for a design's extra environments, over the same modules (Decision 246)."""

import re

from cloudforge.catalog.loader import Catalog
from cloudforge.environments import environment_design
from cloudforge.generate import ansible
from cloudforge.generate.addons import TERRAFORM
from cloudforge.generate.common import GenerationError, resource_prefix
from cloudforge.ir.models import ArchitectureIR

_WORKFLOW = "infra/.github/workflows/terraform.yml"
# Terraform does not allow a variable here, so production's modules carry the guard and the others
# do not. It is the only difference the shared modules may have.
_GUARD = re.compile(r"\n+  lifecycle \{\n    prevent_destroy = true\n  \}")
_SIZES = {"same": "the same size as the design", "small": "one copy of each part, no standby"}


def _own(name: str, environment: str) -> bool:
    return name.startswith((f"infra/envs/{environment}/", f"config/inventories/{environment}/"))


def _modules(files: dict[str, str]) -> dict[str, str]:
    return {n: t for n, t in files.items() if n.startswith("infra/modules/")}


def _bare(files: dict[str, str]) -> dict[str, str]:
    return {n: "\n".join(_GUARD.sub("", t).split()) for n, t in _modules(files).items()}


def _workflow(text: str, environment: str) -> str:
    """Its own checks and plan, with its own variables file."""
    secret = f"TFVARS_{environment.upper()}"
    named = text.replace("name: terraform\n", f"name: terraform-{environment}\n", 1)
    changed = named.replace("secrets.TFVARS ", f"secrets.{secret} ")
    if named == text or changed == named:
        raise GenerationError("the pipeline template no longer names its secret as expected")
    return changed.replace("as the TFVARS secret", f"as the {secret} secret")


def _readme(ir: ArchitectureIR) -> str:
    rows = "\n".join(f"| `{e.id}` | `envs/{e.id}` | {_SIZES[e.size]} |" for e in ir.environments)
    return f"""
## Environments

Every environment uses the modules in `modules/`, so a change is tested in one before the next.

| Environment | Folder | Size |
|---|---|---|
| `{ir.project.environment}` | `envs/{ir.project.environment}` | the design |
{rows}

- Apply each folder as described above. The state bucket is created once; every environment has
  its own state inside it. Give each its own cloud account, subscription or project where you can.
- Each has its own workflow in `.github/workflows` and its own variables secret, `TFVARS_<NAME>`.
- Protection against deletion applies to all of them when one is `prod`, because they share the
  modules. Remove `prevent_destroy` deliberately before you destroy a test environment.
- They use the same private address range, so they cannot be peered with each other.
"""


def add(files: dict[str, str], ir: ArchitectureIR, catalog: Catalog, cloud: str) -> dict[str, str]:
    """``files`` is the design's own environment; returns it with the extra ones added."""
    if not ir.environments:
        return files
    result = dict(files)
    prefixes = {resource_prefix(ir.project.name, ir.project.environment)}
    for extra in ir.environments:
        design = environment_design(ir, extra, catalog)
        prefix = resource_prefix(design.project.name, extra.id)
        if prefix in prefixes:
            raise GenerationError(
                f"{extra.id}: another environment would get the same resource names and Terraform "
                "state; shorten the project name"
            )
        prefixes.add(prefix)
        built = TERRAFORM[cloud](design, catalog) | ansible.generate(design, catalog, cloud)
        if _bare(built) != _bare(files):
            raise GenerationError(f"{extra.id}: this size needs different modules than the design")
        if extra.id == "prod":  # the copy with the guards serves every environment
            result |= _modules(built)
        result |= {n: t for n, t in built.items() if _own(n, extra.id)}
        result[_WORKFLOW.replace("terraform.yml", f"terraform-{extra.id}.yml")] = _workflow(
            built[_WORKFLOW], extra.id
        )
    result["infra/README.md"] = result["infra/README.md"].rstrip("\n") + "\n" + _readme(ir)
    return result
