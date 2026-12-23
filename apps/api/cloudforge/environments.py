"""One design, several environments (Decision 246).

The design describes its own environment, usually production. Each extra one is the same design
with a different name, its own web domain and, when it is small, one copy of every scaled part.
Nothing else may differ, so what is tested in one environment is what runs in the next.
"""

from cloudforge.catalog.loader import Catalog
from cloudforge.generate.common import PREFIX, resource_prefix, slug
from cloudforge.ir.models import ArchitectureIR, ExtraEnvironment

_ONE = ("min_instances", "min_nodes")
_OFF = ("multi_zone", "per_zone")
_AVERAGE = ("avg_instances", "avg_nodes")


def environment_design(
    ir: ArchitectureIR, extra: ExtraEnvironment, catalog: Catalog
) -> ArchitectureIR:
    """The design as it is built, priced and checked in one extra environment."""
    found = ir.model_copy(deep=True)
    found.project.environment = extra.id
    found.environments = []
    found.landing_zone = False
    # Resource names and Terraform state start with "project-environment", cut to a fixed length.
    # Shorten the project part instead, so no two environments can ever share them.
    if not resource_prefix(ir.project.name, extra.id).endswith(f"-{extra.id}"):
        found.project.name = slug(ir.project.name)[: PREFIX - 1 - len(extra.id)].rstrip("-")
    for node in found.nodes:
        entry = catalog.kinds[node.kind]
        if "domain" in entry.props:
            domain = catalog.resolve_props(node.kind, node.props)["domain"]
            node.props["domain"] = f"{extra.id}.{domain}"
        if extra.size == "same":
            continue
        node.props |= {k: 1 for k in _ONE if k in entry.props}
        node.props |= {k: False for k in _OFF if k in entry.props}
        node.usage |= {k: 1 for k in _AVERAGE if k in entry.usage}
    return found
