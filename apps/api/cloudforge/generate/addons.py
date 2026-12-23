"""Parts that plug into any design as one self-contained module (Decision 256).

The clouds' generators build the network, compute, data and edge, and know nothing of these. The
design is generated without them, then ``modules/addons`` and ``addons.tf`` are added, using the
identities the security module already gives each workload. A new part of this kind needs a
catalogue entry, a block in each cloud's module and a line here; no generator changes.
"""

from collections.abc import Callable
from functools import partial
from ipaddress import ip_address, ip_network
from typing import Any

import yaml

from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.sizes import addon_size
from cloudforge.generate import aws, azure, gcp
from cloudforge.generate.common import GenerationError, Map, module_call, template_files
from cloudforge.generate.hcl import Expr, to_hcl
from cloudforge.ir.models import ArchitectureIR, Node
from cloudforge.ir.validate import validate_graph

_BASE = {"aws": aws.generate, "azure": azure.generate, "gcp": gcp.generate}

# Kind, the module's variable, and the props each cloud's block takes.
_PROPS: dict[str, tuple[str, dict[str, tuple[str, ...]]]] = {
    "container_registry": ("registries", dict.fromkeys(_BASE, ("keep_images",))),
    "event_stream": (
        "event_streams",
        {
            "aws": ("capacity_units", "retention_hours"),
            "azure": ("capacity_units", "retention_hours"),
            "gcp": ("retention_hours",),
        },
    ),
    "search_index": (
        "search_indexes",
        {
            "aws": ("aws_type", "copies", "storage_gb"),
            "azure": ("azure_sku", "copies"),
            "gcp": (),
        },
    ),
    "data_warehouse": (
        "data_warehouses",
        {"aws": ("aws_rpu",), "azure": ("azure_sku",), "gcp": ("size",)},
    ),
    "vpn_connection": ("vpns", dict.fromkeys(_BASE, ("peer_ip", "remote_cidr"))),
    "shared_files": ("file_shares", dict.fromkeys(_BASE, ("storage_gb",))),
    "workflow": ("workflows", dict.fromkeys(_BASE, ("name",))),
    "event_bus": ("event_buses", {"aws": ("name",), "azure": ("name",), "gcp": ()}),
    "ai_model": (
        "ai_models",
        {"aws": ("model_id", "profile_id"), "azure": (), "gcp": ("model_id",)},
    ),
    "user_directory": (
        "user_directories",
        {
            "aws": ("self_sign_up", "mfa", "min_password_length"),
            "azure": (),
            "gcp": ("self_sign_up", "mfa"),
        },
    ),
}
KINDS = frozenset(_PROPS)
# What a workload may do with the part it calls. A stream it is called by, it reads.
_ACCESS = {
    "container_registry": "pull",
    "event_stream": "write",
    "search_index": "search",
    "data_warehouse": "query",
    "shared_files": "files",
    "workflow": "start",
    "event_bus": "publish",
    "ai_model": "invoke",
}
_IN_NETWORK = {
    "aws": {"search_index", "data_warehouse", "shared_files", "vpn_connection"},
    "azure": {"shared_files", "vpn_connection"},
    "gcp": {"shared_files", "vpn_connection"},
}
# What Google Cloud's firewall rules can open to an office: the rest have no address inside.
_GCP_REACHABLE = {"vm_group", "vm_single"}
_BY_HAND = {
    ("any", "vpn_connection"): (
        "`{id}`: enter the tunnel settings from `terraform output -json vpn_settings` on that "
        "device. They hold the shared key: treat them as a password."
    ),
    ("any", "shared_files"): (
        "`{id}`: the folder is created and reachable; mount it inside each workload yourself."
    ),
    ("any", "workflow"): (
        "`{id}`: it is created with one step that does nothing. Write your steps in "
        "`infra/modules/addons`, and give its own identity access to what they call."
    ),
    ("azure", "workflow"): (
        "`{id}`: Azure has no role that only starts a Logic App. Add a trigger, such as a queue."
    ),
    ("azure", "shared_files"): (
        "`{id}`: workloads sign in to the share with their Entra identity over SMB; keys are off."
    ),
    ("gcp", "event_bus"): (
        "`{id}`: this app does not build Eventarc. For your own events use a topic, or add "
        "Eventarc triggers."
    ),
    ("aws", "ai_model"): (
        "`{id}`: turn on access to the model in Amazon Bedrock once for the account. Requests may "
        "be answered in any region its inference profile covers."
    ),
    ("azure", "ai_model"): (
        "`{id}`: deploy Claude in the Microsoft Foundry portal, in a region Microsoft lists for "
        "it, and give each workload's identity access to that resource. "
        "https://learn.microsoft.com/en-us/azure/foundry/foundry-models/how-to/use-foundry-models-claude"
    ),
    ("gcp", "ai_model"): (
        "`{id}`: turn the model on in Model Garden once for the project, and check it is offered "
        "in your region. Access is for the whole project; Google has no narrower role."
    ),
    ("gcp", "search_index"): (
        "`{id}`: Google Cloud has no managed search engine of its own. Run Elastic Cloud from the "
        "Google Cloud Marketplace, or use PostgreSQL full-text search in Cloud SQL to begin with."
    ),
    ("azure", "data_warehouse"): (
        "`{id}`: the Fabric capacity bills every hour until you pause it. Assign it to a workspace "
        "in the Fabric portal, create the warehouse there, and give each workload's identity a "
        "role in that workspace; Terraform's Azure provider cannot do these steps."
    ),
    ("azure", "user_directory"): (
        "`{id}`: Terraform cannot create an Entra External ID tenant. Create one in the Entra "
        "admin centre, register your application in it, and give your app its client id. "
        "https://learn.microsoft.com/en-us/entra/external-id/customers/quickstart-tenant-setup"
    ),
    ("azure", "container_registry"): (
        "`{id}`: the Standard tier keeps every image. Schedule `az acr run --cmd 'acr purge ...'` "
        "to remove old ones."
    ),
    ("gcp", "user_directory"): (
        "`{id}`: Identity Platform's password rules are set in the console, and a project has one "
        "configuration, shared by every directory in it."
    ),
}
_CONTEXT: dict[str, dict[str, Any]] = {
    "aws": {
        "kms_key_arn": Expr("module.security.kms_key_arn"),
        "role_arns": Expr("module.security.role_arns"),
    },
    "azure": {
        "location": Expr("module.security.location"),
        "resource_group_name": Expr("module.security.resource_group_name"),
        "suffix": Expr("module.security.suffix"),
        "tags": Expr("local.tags"),
        "principal_ids": Expr("module.security.principal_ids"),
        "admin_object_id": Expr("module.security.object_id"),
    },
    "gcp": {
        "region": Expr("var.region"),
        "project_id": Expr("var.project_id"),
        "members": Expr("module.security.members"),
    },
}


_ROUTE_TABLES = """
output "route_table_ids" {
  description = "Route table ids by subnet, for routes to an office."
  value       = { for k, v in aws_route_table.this : k => v.id }
}
"""


def _without(ir: ArchitectureIR) -> tuple[ArchitectureIR, list[Node]]:
    mine = [n for n in ir.nodes if n.kind in KINDS]
    ids = {n.id for n in mine}
    rest = ir.model_copy(
        update={
            "nodes": [n for n in ir.nodes if n.id not in ids],
            "edges": [e for e in ir.edges if e.from_ not in ids and e.to not in ids],
        }
    )
    return rest, mine


def _grants(ir: ArchitectureIR, mine: dict[str, Node]) -> Map:
    kinds = {n.id: n.kind for n in ir.nodes}
    grants = Map()
    for edge in ir.edges:
        comment = f"ir edge: {edge.from_} -> {edge.to}"
        if edge.to in mine and (access := _ACCESS.get(kinds[edge.to])) and edge.from_ in kinds:
            workload, target = edge.from_, edge.to
        elif edge.from_ in mine and kinds[edge.from_] == "event_stream":
            workload, target, access = edge.to, edge.from_, "read"
        else:
            continue
        grants.add(
            f"{workload}.{target}.{access}",
            {"workload": workload, "target": target, "access": access},
            comment,
        )
    return grants


def _network(cloud: str, ir: ArchitectureIR, nodes: list[Node], catalog: Catalog) -> dict[str, Any]:
    """What the parts that live inside the network need to know about it."""
    inside = [n for n in nodes if n.kind in _IN_NETWORK[cloud]]
    if not inside:
        return {}
    networks = [n for n in ir.nodes if n.kind == "network"]
    if not networks:
        raise GenerationError(f"{inside[0].id}: this needs a network")
    cidr = catalog.resolve_props("network", networks[0].props)["cidr"]
    for node in inside:
        if node.kind == "vpn_connection":
            props = catalog.resolve_props(node.kind, node.props)
            remote = props["remote_cidr"]
            try:
                usable = ip_address(props["peer_ip"]).is_global
            except ValueError:
                usable = False
            if not usable:  # the default is an example address that belongs to no one
                raise GenerationError(
                    f"{node.id}: set the public address of the office's own VPN device"
                )
            if ip_network(remote).overlaps(ip_network(cidr)):
                raise GenerationError(f"{node.id}: {remote} overlaps this network's own {cidr}")
    if cloud == "azure":
        return {
            "vnet_id": Expr("module.network.vnet_id"),
            "subnet_ids": Expr("module.network.subnet_ids"),
            "network_cidr": cidr,
        }
    if cloud == "gcp":
        return {"network_id": Expr("module.network.network_id"), "network_cidr": cidr}
    # The data tier, else a private one.
    tiers = {
        catalog.resolve_props(n.kind, n.props)["tier"]: n.id
        for n in ir.nodes
        if n.kind == "subnet_tier"
    }
    tier = tiers.get("data") or tiers.get("private")
    if tier is None or ir.placement.zones < 2:
        raise GenerationError(
            f"{inside[0].id}: on AWS this needs a network with a data or private subnet group and "
            "at least two zones"
        )
    context: dict[str, Any] = {
        "vpc_id": Expr("module.network.vpc_id"),
        "subnet_ids": Expr(f'module.network.subnet_ids["{tier}"]'),
        "security_group_ids": Expr("module.network.security_group_ids"),
    }
    if any(n.kind == "vpn_connection" for n in inside):
        context["route_table_ids"] = Expr("module.network.route_table_ids")
    return context


def _office(
    cloud: str, ir: ArchitectureIR, mine: dict[str, Node], notes: list[str]
) -> tuple[Map, Map]:
    """What each VPN may reach, and which queues each event bus delivers to."""
    kinds = {n.id: n.kind for n in ir.nodes}
    flows, deliveries = Map(), Map()
    for edge in ir.edges:
        source = mine.get(edge.from_)
        key, comment = f"{edge.from_}.{edge.to}", f"ir edge: {edge.from_} -> {edge.to}"
        if source is None:
            continue
        if source.kind == "event_bus":
            deliveries.add(key, {"bus": edge.from_, "queue": edge.to}, comment)
        if source.kind != "vpn_connection":
            continue
        if cloud == "gcp" and kinds[edge.to] not in _GCP_REACHABLE:
            notes.append(
                f"`{edge.from_}` to `{edge.to}`: on Google Cloud this part has no address inside "
                "the network, so the VPN alone does not reach it. Add an internal load balancer or "
                "Private Service Connect."
            )
            continue
        # Container Apps ingress listens on 443 whatever port the container uses.
        ingress = cloud == "azure" and kinds[edge.to] == "container_service"
        value = {"vpn": edge.from_, "target": edge.to, "port": 443 if ingress else edge.port}
        if cloud == "azure":
            value["priority"] = 1000 + 10 * len(flows.values)
        flows.add(key, value, comment)
    return flows, deliveries


def _ai_model(cloud: str, tier: str, ir: ArchitectureIR, catalog: Catalog) -> dict[str, str]:
    """The model a tier means on this cloud, from the AI catalogue."""
    path = catalog.root / "ai" / "models" / f"{cloud}.yaml"
    data = yaml.safe_load(path.read_text("utf-8"))
    model_id = data["tiers"][tier]
    note = next(m for m in data["chat"] if m["id"] == model_id).get("note", "")
    region = catalog.regions[ir.placement.primary_region].aws
    area = {"ap-southeast-2": "au", "ap-southeast-4": "au", "ap-northeast-1": "jp"}
    local = f"{area.get(region, region.split('-')[0])}.{model_id}"
    # A profile is used only when the model's own page lists it.
    listed = {word.strip(",.") for word in note.split()}
    return {
        "model_id": model_id,
        "profile_id": local if local in listed else f"global.{model_id}",
    }


def builds(kind: str, cloud: str) -> bool:
    """Whether this app writes Terraform for the add-on kind on the cloud."""
    return bool(_PROPS[kind][1][cloud])


def _root(cloud: str, maps: dict[str, Map], protect: bool, network: dict[str, Any]) -> str:
    body = "\n\n".join(
        f"  {name} = {to_hcl(m.values, 1, comments=m.comments)}" for name, m in maps.items()
    )
    context = _CONTEXT[cloud] | network
    if cloud == "aws":
        context["protect"] = protect
    call = module_call(
        "addons",
        {"name": Expr("var.name")} | context | {n: Expr(f"local.{n}") for n in maps},
        "\n  depends_on = [module.security]\n" if cloud == "gcp" else "",
    )
    outputs = 'output "addon_ids" {\n  description = "Add-on parts by node id."'
    outputs += "\n  value       = module.addons.ids\n}\n"
    if maps.get("user_directories") and cloud == "aws":
        outputs += (
            '\noutput "sign_in_client_ids" {\n'
            '  description = "Client id your application signs people in with."\n'
            "  value       = module.addons.app_client_ids\n}\n"
        )
    if maps.get("vpns"):
        outputs += (
            '\noutput "vpn_settings" {\n'
            '  description = "Tunnel settings for the office device, with the shared key."\n'
            "  value       = module.addons.vpn_settings\n  sensitive   = true\n}\n"
        )
    return f"locals {{\n{body}\n}}\n\n{call}\n{outputs}"


def generate(cloud: str, ir: ArchitectureIR, catalog: Catalog) -> dict[str, str]:
    """One cloud's Terraform, with any add-on parts."""
    if issues := validate_graph(ir, catalog):
        raise GenerationError("; ".join(i.message for i in issues))
    base, nodes = _without(ir)
    files = _BASE[cloud](base, catalog)
    if not nodes:
        return files

    mine = {n.id: n for n in nodes}
    maps: dict[str, Map] = {}
    notes: list[str] = []
    for node in nodes:
        variable, by_cloud = _PROPS[node.kind]
        for scope in ("any", cloud):
            if note := _BY_HAND.get((scope, node.kind)):
                notes.append(note.format(id=node.id))
        if not by_cloud[cloud]:
            continue
        props = catalog.resolve_props(node.kind, node.props)
        props |= addon_size(catalog.root, node.kind, str(props.get("size", "")))
        if node.kind == "ai_model":
            props |= _ai_model(cloud, props["tier"], ir, catalog)
        props.setdefault("name", node.name)
        values = {k: props[k] for k in by_cloud[cloud]}
        maps.setdefault(variable, Map()).add(node.id, values)
    network = _network(cloud, ir, nodes, catalog)
    built = {node_id for m in maps.values() for node_id in m.values}
    grants = _grants(ir, {k: v for k, v in mine.items() if k in built})
    flows, deliveries = _office(cloud, ir, {k: v for k, v in mine.items() if k in built}, notes)
    environment = ir.project.environment
    env = f"infra/envs/{environment}"
    result = dict(files)
    if built:
        if grants.values:
            maps["grants"] = grants
        if flows.values:
            maps["office_flows"] = flows
        if deliveries.values:
            maps["deliveries"] = deliveries
            if cloud == "aws":
                network["queue_arns"] = Expr("module.data.queue_arns")
            else:
                network["queue_ids"] = Expr("module.data.queue_ids")
        if "route_table_ids" in network:
            result["infra/modules/network/outputs.tf"] += _ROUTE_TABLES
        for path in template_files(catalog.root / "templates" / cloud / "modules" / "addons"):
            result[f"infra/modules/addons/{path.name}"] = path.read_text("utf-8")
        result["infra/modules/addons/versions.tf"] = files["infra/modules/security/versions.tf"]
        if cloud != "aws":  # its security module also uses random; this one does not
            provider = {"azure": "azurerm", "gcp": "google"}[cloud]
            versions = {"azure": azure._required_providers, "gcp": gcp._required_providers}
            result["infra/modules/addons/versions.tf"] = versions[cloud]([provider, "random"])
        result["infra/modules/addons/README.md"] = (
            "# addons\n\nInputs are described in `variables.tf`, outputs in `outputs.tf`.\n"
        )
        result[f"{env}/addons.tf"] = _root(cloud, maps, environment == "prod", network)
        test = files[f"{env}/tests/plan.tftest.hcl"]
        count = f"length(module.addons.ids) == {len(built)}"
        result[f"{env}/tests/plan.tftest.hcl"] = (
            test.rstrip()[:-1].rstrip()
            + f"\n\n  assert {{\n    condition     = {count}\n"
            + f'    error_message = "expected {len(built)} add-on parts"\n  }}\n}}\n'
        )
    if notes:
        listed = "\n".join(f"- {n}" for n in notes)
        result["infra/README.md"] = (
            files["infra/README.md"].rstrip("\n") + f"\n\n## To finish by hand\n\n{listed}\n"
        )
    return result


TERRAFORM: dict[str, Callable[[ArchitectureIR, Catalog], dict[str, str]]] = {
    cloud: partial(generate, cloud) for cloud in _BASE
}
