"""Render an AWS Terraform project from the IR.

The modules under packages/catalog/templates/aws are fixed HCL. This file only decides which
of them to include and writes the values and wiring that come from the design.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from cloudforge.catalog.loader import Catalog
from cloudforge.generate.hcl import Expr, attributes, to_hcl
from cloudforge.ir.models import INTERNET, ArchitectureIR, Edge, Node
from cloudforge.ir.validate import validate_graph

PROVIDERS = {
    "aws": ("hashicorp/aws", "~> 6.0"),
    "random": ("hashicorp/random", "~> 3.0"),
    "archive": ("hashicorp/archive", "~> 2.0"),
}
TERRAFORM_VERSION = ">= 1.11.0, < 2.0.0"  # satisfies both Terraform and OpenTofu
TFLINT_AWS = "0.50.0"

SUBNET_KINDS = {
    "load_balancer_http",
    "vm_group",
    "vm_single",
    "container_service",
    "kubernetes",
    "sql_database",
    "cache",
}
COMPUTE = {"vm_group", "vm_single", "container_service", "kubernetes", "function"}
DATA = {
    "object_storage",
    "sql_database",
    "nosql_database",
    "cache",
    "queue",
    "pubsub_topic",
    "backup_policy",
}
EDGE = {"load_balancer_http", "api_gateway", "cdn", "waf", "dns_zone", "static_site"}
ROLE_SERVICE = {
    "vm_group": "ec2.amazonaws.com",
    "vm_single": "ec2.amazonaws.com",
    "container_service": "ecs-tasks.amazonaws.com",
    "function": "lambda.amazonaws.com",
}
IDENTITY_SERVICE = {
    "compute": "ec2.amazonaws.com",
    "container": "ecs-tasks.amazonaws.com",
    "function": "lambda.amazonaws.com",
}
FARGATE = {
    256: [512, 1024, 2048],
    512: list(range(1024, 4097, 1024)),
    1024: list(range(2048, 8193, 1024)),
    2048: list(range(4096, 16385, 1024)),
    4096: list(range(8192, 30721, 1024)),
    8192: list(range(16384, 61441, 4096)),
    16384: list(range(32768, 122881, 8192)),
}


class GenerationError(Exception):
    """The design is valid but this generator cannot build it. The message names the node."""


@dataclass
class _Map:
    """One local map: values by node id, each preceded by its traceability comment."""

    values: dict[str, Any] = field(default_factory=dict)
    comments: dict[str, str] = field(default_factory=dict)

    def add(self, key: str, value: Any, comment: str | None = None) -> None:
        self.values[key] = value
        self.comments[key] = comment or f"ir node: {key}"


class _Design:
    def __init__(self, ir: ArchitectureIR, catalog: Catalog) -> None:
        issues = validate_graph(ir, catalog)
        if issues:
            raise GenerationError("; ".join(i.message for i in issues))
        self.ir = ir
        self.catalog = catalog
        self.nodes = {n.id: n for n in ir.nodes}
        sizes = catalog.root / "sizes" / "aws.yaml"
        self.sizes: dict[str, list[dict[str, Any]]] = yaml.safe_load(sizes.read_text("utf-8"))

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
        override = node.overrides.aws.get("instance_type")
        if override is not None:
            if not (isinstance(override, str) and re.fullmatch(r"[a-z0-9.\-]+", override)):
                raise GenerationError(f"{node.id}: instance_type override is not a valid type")
            return override
        for entry in self.sizes[ladder]:
            if entry["vcpu"] >= vcpu and entry["memory_gb"] >= memory:
                return str(entry["type"])
        raise GenerationError(f"{node.id}: no {ladder} size has {vcpu} vCPU and {memory} GB")

    def subnets(self, node: Node) -> Expr:
        return Expr(f'module.network.subnet_ids["{node.parent}"]')


def _sg(node_id: str) -> Expr:
    return Expr(f'module.network.security_group_ids["{node_id}"]')


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "app"


def _unsupported(node: Node, target: Node, advice: str) -> GenerationError:
    return GenerationError(
        f"{node.id} -> {target.id}: not supported on AWS ({node.kind} to {target.kind}). {advice}"
    )


# Wiring per module -------------------------------------------------------------------------------


def _network(d: _Design, maps: dict[str, _Map]) -> None:
    networks = d.of("network")
    if len(networks) > 1:
        raise GenerationError("only one network per design is supported")
    if not networks:
        return
    tiers = maps["subnet_tiers"]
    for index, node in enumerate(d.of("subnet_tier")):
        if index >= 16:
            raise GenerationError(f"{node.id}: at most 16 subnet tiers fit in the network")
        tiers.add(node.id, {"tier": d.props(node)["tier"], "index": index})

    for node in d.of(*SUBNET_KINDS):
        maps["security_groups"].add(
            node.id,
            {"description": f"{node.kind} {node.id}", "https_egress": node.kind in COMPUTE},
        )
    in_sg = maps["security_groups"].values
    for edge in d.ir.edges:
        if edge.from_ in in_sg and edge.to in in_sg:
            protocol = "udp" if edge.protocol == "udp" else "tcp"
            maps["sg_rules"].add(
                f"{edge.from_}.{edge.to}",
                {"from": edge.from_, "to": edge.to, "port": edge.port, "protocol": protocol},
                f"ir edge: {edge.from_} -> {edge.to}",
            )
    for node in d.of("load_balancer_http"):
        direct = [e for e, _ in d.into(node.id, INTERNET, "waf", "dns_zone")]
        if direct:
            for port in sorted({e.port for e in direct} | {80, 443}):
                maps["public_ingress"].add(
                    f"{node.id}.{port}", {"to": node.id, "port": port}, f"ir node: {node.id}"
                )
        elif d.into(node.id, "cdn"):
            maps["cdn_ingress"].add(node.id, {"to": node.id, "port": 443})


def _data(d: _Design, maps: dict[str, _Map], zones: int) -> None:
    for node in d.of("object_storage"):
        p = d.props(node)
        if targets := d.out(node.id, "function"):
            raise _unsupported(node, targets[0][1], "Publish to a queue from the application.")
        maps["buckets"].add(
            node.id,
            {"versioning": p["versioning"], "noncurrent_expiry_days": p["noncurrent_expiry_days"]},
        )
    for node in d.of("sql_database"):
        p = d.props(node)
        if zones < 2:
            raise GenerationError(f"{node.id}: an RDS subnet group needs at least two zones")
        postgres = p["engine"] == "postgresql"
        maps["sql_databases"].add(
            node.id,
            {
                "engine": "postgres" if postgres else "mysql",
                "engine_version": "17" if postgres else "8.4",
                "parameter_family": "postgres17" if postgres else "mysql8.4",
                "instance_class": d.size(node, "database", p["vcpu"], p["memory_gb"]),
                "storage_gb": p["storage_gb"],
                "multi_zone": p["multi_zone"],
                "backup_retention_days": p["backup_retention_days"],
                "subnet_ids": d.subnets(node),
                "security_group_id": _sg(node.id),
            },
        )
    for node in d.of("nosql_database"):
        p = d.props(node)
        maps["tables"].add(
            node.id,
            {
                "partition_key": p["partition_key"],
                "point_in_time_recovery": p["point_in_time_recovery"],
            },
        )
    for node in d.of("cache"):
        p = d.props(node)
        maps["caches"].add(
            node.id,
            {
                "node_type": d.size(node, "cache", 1, p["memory_gb"]),
                "multi_zone": p["multi_zone"] and zones > 1,
                "subnet_ids": d.subnets(node),
                "security_group_id": _sg(node.id),
            },
        )
    for node in d.of("queue"):
        p = d.props(node)
        maps["queues"].add(
            node.id,
            {
                "visibility_timeout_seconds": p["visibility_timeout_seconds"],
                "max_receive_count": p["max_receive_count"],
            },
        )
    for node in d.of("pubsub_topic"):
        maps["topics"].add(node.id, {})
        for _, target in d.out(node.id):
            if target.kind != "queue":
                raise _unsupported(node, target, "Put a queue between them.")
            maps["subscriptions"].add(
                f"{node.id}.{target.id}",
                {"topic": node.id, "queue": target.id},
                f"ir edge: {node.id} -> {target.id}",
            )
    for node in d.of("backup_policy"):
        p = d.props(node)
        targets = d.out(node.id)
        maps["backup_policies"].add(
            node.id,
            {
                "frequency": p["frequency"],
                "retention_days": p["retention_days"],
                "targets": [t.id for _, t in targets],
                "extra_arns": [
                    Expr(f'module.compute.instance_arns["{t.id}"]')
                    for _, t in targets
                    if t.kind == "vm_single"
                ],
            },
        )


def _statements(d: _Design, node: Node) -> tuple[list[dict[str, Any]], bool]:
    """Least-privilege statements for what a workload's edges point at."""
    statements: list[dict[str, Any]] = []
    needs_kms = False

    def allow(actions: list[str], *resources: str) -> None:
        statements.append({"actions": actions, "resources": [Expr(r) for r in resources]})

    for _, target in d.out(node.id):
        t = target.id
        match target.kind:
            case "sql_database":
                allow(["secretsmanager:GetSecretValue"], f'module.data.sql_secret_arns["{t}"]')
            case "cache":
                allow(["secretsmanager:GetSecretValue"], f'module.data.cache_secret_arns["{t}"]')
            case "nosql_database":
                allow(
                    [
                        "dynamodb:GetItem",
                        "dynamodb:PutItem",
                        "dynamodb:UpdateItem",
                        "dynamodb:DeleteItem",
                        "dynamodb:Query",
                    ],
                    f'module.data.table_arns["{t}"]',
                )
            case "queue":
                allow(["sqs:SendMessage"], f'module.data.queue_arns["{t}"]')
            case "pubsub_topic":
                allow(["sns:Publish"], f'module.data.topic_arns["{t}"]')
            case "object_storage":
                allow(["s3:ListBucket"], f'module.data.bucket_arns["{t}"]')
                allow(["s3:GetObject", "s3:PutObject"], f'"${{module.data.bucket_arns["{t}"]}}/*"')
            case "secrets":
                allow(["secretsmanager:GetSecretValue"], f'module.security.secret_arns["{t}"]')
            case _:
                continue
        needs_kms = True
    for _, source in d.into(node.id, "queue"):
        assert source is not None
        allow(
            ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"],
            f'module.data.queue_arns["{source.id}"]',
        )
        needs_kms = True
    return statements, needs_kms


def _security(d: _Design, maps: dict[str, _Map]) -> None:
    for node in d.of("kms_key"):
        maps["kms_keys"].add(
            node.id, {"deletion_window_days": d.props(node)["deletion_window_days"]}
        )
    for node in d.of("secrets"):
        maps["secrets"].add(
            node.id, {"recovery_window_days": d.props(node)["recovery_window_days"]}
        )
    for node in d.of(*ROLE_SERVICE, "workload_identity"):
        service = (
            IDENTITY_SERVICE[d.props(node)["service"]]
            if node.kind == "workload_identity"
            else ROLE_SERVICE[node.kind]
        )
        statements, needs_kms = _statements(d, node)
        maps["workload_roles"].add(
            node.id,
            {"service": service, "needs_kms": needs_kms, "statements": statements},
            f"ir node: {node.id} (identity)",
        )


def _target_groups(d: _Design, node_id: str) -> list[Expr]:
    return [
        Expr(f'module.edge.target_group_arns["{source.id}"]')
        for _, source in d.into(node_id, "load_balancer_http")
        if source
    ]


def _fargate(node: Node, vcpu: float, memory_gb: float) -> tuple[int, int]:
    for cpu, memories in FARGATE.items():
        if cpu >= vcpu * 1024:
            for memory in memories:
                if memory >= memory_gb * 1024:
                    return cpu, memory
    raise GenerationError(f"{node.id}: no Fargate size has {vcpu} vCPU and {memory_gb} GB")


def _compute(d: _Design, maps: dict[str, _Map]) -> None:
    def profile(node_id: str) -> Expr:
        return Expr(f'module.security.instance_profile_names["{node_id}"]')

    def role(node_id: str) -> Expr:
        return Expr(f'module.security.role_arns["{node_id}"]')

    for node in d.of("vm_group"):
        p = d.props(node)
        maps["vm_groups"].add(
            node.id,
            {
                "instance_type": d.size(node, "compute", p["vcpu"], p["memory_gb"]),
                "min_instances": p["min_instances"],
                "max_instances": p["max_instances"],
                "os_disk_gb": p["os_disk_gb"],
                "subnet_ids": d.subnets(node),
                "security_group_id": _sg(node.id),
                "instance_profile_name": profile(node.id),
                "target_group_arns": _target_groups(d, node.id),
            },
        )
    for node in d.of("vm_single"):
        p = d.props(node)
        maps["vms"].add(
            node.id,
            {
                "instance_type": d.size(node, "compute", p["vcpu"], p["memory_gb"]),
                "os_disk_gb": p["os_disk_gb"],
                "subnet_ids": d.subnets(node),
                "security_group_id": _sg(node.id),
                "instance_profile_name": profile(node.id),
                "target_group_arns": _target_groups(d, node.id),
            },
        )
    for node in d.of("container_service"):
        p = d.props(node)
        cpu, memory = _fargate(node, p["vcpu"], p["memory_gb"])
        inbound = d.into(node.id, "load_balancer_http")
        maps["container_services"].add(
            node.id,
            {
                "cpu_units": cpu,
                "memory_mib": memory,
                "min_instances": p["min_instances"],
                "max_instances": p["max_instances"],
                "port": inbound[0][0].port if inbound else p["container_port"],
                "image": Expr(f'var.images["{node.id}"]'),
                "subnet_ids": d.subnets(node),
                "security_group_id": _sg(node.id),
                "task_role_arn": role(node.id),
                "target_group_arns": _target_groups(d, node.id),
            },
        )
    for node in d.of("kubernetes"):
        p = d.props(node)
        maps["clusters"].add(
            node.id,
            {
                "version": p["version"],
                "instance_type": d.size(node, "compute", p["node_vcpu"], p["node_memory_gb"]),
                "min_nodes": p["min_nodes"],
                "max_nodes": p["max_nodes"],
                "subnet_ids": d.subnets(node),
                "security_group_id": _sg(node.id),
            },
        )
    for node in d.of("function"):
        p = d.props(node)
        maps["functions"].add(
            node.id,
            {
                "runtime": p["runtime"],
                "memory_mb": p["memory_mb"],
                "timeout_seconds": p["timeout_seconds"],
                "reserved_concurrency": 20,
                "role_arn": role(node.id),
                "environment": {"CLOUDFORGE_NODE": node.id},
            },
        )
        for _, source in d.into(node.id, "queue"):
            assert source is not None
            maps["queue_triggers"].add(
                f"{source.id}.{node.id}",
                {
                    "queue_arn": Expr(f'module.data.queue_arns["{source.id}"]'),
                    "function": node.id,
                },
                f"ir edge: {source.id} -> {node.id}",
            )


def _edge(d: _Design, maps: dict[str, _Map], zones: int) -> None:
    for node in d.of("load_balancer_http"):
        if zones < 2:
            raise GenerationError(f"{node.id}: a load balancer needs at least two zones")
        targets = d.out(node.id)
        if not targets:
            raise GenerationError(f"{node.id}: connect the load balancer to a backend")
        if len(targets) > 1:
            raise GenerationError(f"{node.id}: one backend per load balancer is supported")
        edge, target = targets[0]
        if target.kind == "function":
            raise _unsupported(node, target, "Use an API gateway for functions.")
        maps["load_balancers"].add(
            node.id,
            {
                "internal": not d.into(node.id, INTERNET, "waf", "dns_zone", "cdn"),
                "subnet_ids": d.subnets(node),
                "security_group_id": _sg(node.id),
                "health_check_path": d.props(node)["health_check_path"],
                "target_port": edge.port,
                "target_protocol": "HTTPS" if edge.protocol == "https" else "HTTP",
                "target_type": "instance" if target.kind.startswith("vm_") else "ip",
            },
        )

    for node in d.of("api_gateway"):
        p = d.props(node)
        maps["apis"].add(
            node.id,
            {
                "throttle_rps": p["throttle_rps"],
                "throttle_burst": p["throttle_burst"],
                "require_auth": p["require_auth"],
            },
        )
        for index, (_, target) in enumerate(d.out(node.id)):
            if target.kind != "function":
                raise _unsupported(node, target, "HTTP APIs here integrate with functions only.")
            maps["api_functions"].add(
                f"{node.id}.{target.id}",
                {
                    "api": node.id,
                    "route_key": "$default" if index == 0 else f"ANY /{target.id}/{{proxy+}}",
                    "invoke_arn": Expr(f'module.compute.function_invoke_arns["{target.id}"]'),
                    "function_name": Expr(f'module.compute.function_names["{target.id}"]'),
                },
                f"ir edge: {node.id} -> {target.id}",
            )

    for node in d.of("static_site"):
        maps["static_sites"].add(node.id, {})

    global_wafs: dict[str, str] = {}
    for node in d.of("waf"):
        protects = d.out(node.id)
        if not protects:
            raise GenerationError(f"{node.id}: connect the WAF to what it protects")
        kinds = {t.kind for _, t in protects}
        if "api_gateway" in kinds:
            raise _unsupported(node, protects[0][1], "AWS WAF cannot protect an HTTP API.")
        if len(kinds) > 1:
            raise GenerationError(f"{node.id}: use separate WAFs for CDNs and load balancers")
        is_global = kinds == {"cdn"}
        maps["wafs"].add(
            node.id,
            {"rate_limit": d.props(node)["rate_limit_per_5_min"], "global": is_global},
        )
        for _, target in protects:
            if is_global:
                global_wafs[target.id] = node.id
            else:
                maps["waf_load_balancers"].add(
                    f"{node.id}.{target.id}",
                    {"waf": node.id, "load_balancer": target.id},
                    f"ir edge: {node.id} -> {target.id}",
                )

    origin_types = {"load_balancer_http": "load_balancer", "api_gateway": "api"}
    for node in d.of("cdn"):
        origins = d.out(node.id)
        if len(origins) != 1:
            raise GenerationError(f"{node.id}: a CDN needs exactly one origin")
        _, origin = origins[0]
        if origin.kind == "object_storage":
            raise _unsupported(node, origin, "Use a static site for web content.")
        maps["cdns"].add(
            node.id,
            {
                "cache_seconds": d.props(node)["cache_seconds"],
                "origin_type": origin_types.get(origin.kind, "site"),
                "origin": origin.id,
                "waf": global_wafs.get(node.id),
            },
        )
    # On AWS a static site is a private bucket behind CloudFront, so add one if none is drawn.
    for node in d.of("static_site"):
        if not d.into(node.id, "cdn"):
            maps["cdns"].add(
                node.id,
                {"cache_seconds": 300, "origin_type": "site", "origin": node.id, "waf": None},
            )

    for node in d.of("dns_zone"):
        maps["dns_zones"].add(node.id, {"domain": d.props(node)["domain"]})
        pointed = [t for _, t in d.out(node.id)]
        for target in pointed[:1]:
            while target.kind == "waf":
                target = d.out(target.id)[0][1]
            if target.kind not in ("cdn", "load_balancer_http"):
                raise _unsupported(node, target, "Point DNS at a CDN or load balancer.")
            maps["dns_records"].add(
                node.id,
                {
                    "zone": node.id,
                    "target": target.id,
                    "target_type": "cdn" if target.kind == "cdn" else "load_balancer",
                },
            )


# Files -------------------------------------------------------------------------------------------

MAP_NAMES = {
    "network": ["subnet_tiers", "security_groups", "sg_rules", "public_ingress", "cdn_ingress"],
    "security": ["kms_keys", "secrets", "workload_roles"],
    "data": [
        "buckets",
        "sql_databases",
        "tables",
        "caches",
        "queues",
        "topics",
        "subscriptions",
        "backup_policies",
    ],
    "compute": [
        "vm_groups",
        "vms",
        "container_services",
        "clusters",
        "functions",
        "queue_triggers",
    ],
    "edge": [
        "load_balancers",
        "wafs",
        "waf_load_balancers",
        "apis",
        "api_functions",
        "static_sites",
        "cdns",
        "dns_zones",
        "dns_records",
    ],
}


def _module(name: str, args: dict[str, Any], extra: str = "") -> str:
    body = attributes([(k, to_hcl(v, 1)) for k, v in args.items()], 1)
    return f'module "{name}" {{\n  source = "../../modules/{name}"\n{extra}\n{body}\n}}\n'


def _variable(name: str, kind: str, description: str, default: Any = ..., check: str = "") -> str:
    lines = [f'variable "{name}" {{', f"  type        = {kind}"]
    lines.append(f"  description = {to_hcl(description)}")
    if default is not ...:
        lines.append(f"  default     = {to_hcl(default, 1)}")
    return "\n".join(lines) + "\n" + check + "}\n"


def _output(name: str, description: str, value: str) -> str:
    return (
        f'output "{name}" {{\n  description = {to_hcl(description)}\n  value       = {value}\n}}\n'
    )


def _required_providers(names: list[str], aliases: bool = False) -> str:
    blocks = []
    for name in names:
        source, version = PROVIDERS[name]
        pairs = [("source", to_hcl(source)), ("version", to_hcl(version))]
        if aliases and name == "aws":
            pairs.append(("configuration_aliases", "[aws.global]"))
        blocks.append(f"    {name} = {{\n{attributes(pairs, 3)}\n    }}")
    return (
        f'terraform {{\n  required_version = "{TERRAFORM_VERSION}"\n\n'
        "  required_providers {\n" + "\n".join(blocks) + "\n  }\n}\n"
    )


MODULE_PROVIDERS = {"data": ["aws", "random"], "compute": ["aws", "archive"]}


def generate(ir: ArchitectureIR, catalog: Catalog) -> dict[str, str]:
    """Return every file of the project, keyed by path. Deterministic for a given input."""
    d = _Design(ir, catalog)
    zones = ir.placement.zones
    maps = {name: _Map() for names in MAP_NAMES.values() for name in names}
    steps: list[Callable[[], None]] = [
        lambda: _network(d, maps),
        lambda: _data(d, maps, zones),
        lambda: _security(d, maps),
        lambda: _compute(d, maps),
        lambda: _edge(d, maps, zones),
    ]
    for step in steps:
        step()

    has = {
        "network": bool(d.of("network")),
        "security": True,
        "data": bool(d.of(*DATA)),
        "compute": bool(d.of(*COMPUTE)),
        "edge": bool(d.of(*EDGE)),
        "observability": True,
    }
    used = [m for m, present in has.items() if present]
    environment = ir.project.environment
    name = _slug(f"{ir.project.name}-{environment}")[:20].rstrip("-")
    region = catalog.regions[ir.placement.primary_region].aws
    observability = next(iter(d.of("observability")), None)
    obs = d.props(observability) if observability else None
    retention = obs["log_retention_days"] if obs else 365
    needs_global = bool(maps["wafs"].values or maps["cdns"].values)
    has_lb = bool(maps["load_balancers"].values)
    has_cdn = bool(maps["cdns"].values)
    services = list(maps["container_services"].values)

    variables = [
        _variable("name", "string", "Prefix for every resource name.", name),
        _variable("environment", "string", "Environment name.", environment),
        _variable("region", "string", "AWS region for the deployment.", region),
        _variable("owner", "string", "Owner tag.", ir.project.owner),
        _variable("cost_center", "string", "Cost centre tag.", "unassigned"),
    ]
    tfvars = [f"name        = {to_hcl(name)}", f"region      = {to_hcl(region)}"]
    mock_vars: dict[str, Any] = {}

    def require(var: str, kind: str, description: str, example: Any, mock: Any) -> None:
        variables.append(_variable(var, kind, description))
        tfvars.append(f"{var} = {to_hcl(example)}")
        mock_vars[var] = mock

    arn = "arn:aws:acm:{}:123456789012:certificate/00000000-0000-0000-0000-000000000000"
    if has_lb:
        require(
            "certificate_arn",
            "string",
            "ACM certificate in the deployment region for HTTPS listeners.",
            "arn:aws:acm:REGION:ACCOUNT:certificate/ID",
            arn.format(region),
        )
    if has_cdn:
        require(
            "cdn_certificate_arn",
            "string",
            "ACM certificate in us-east-1 for CloudFront.",
            "arn:aws:acm:us-east-1:ACCOUNT:certificate/ID",
            arn.format("us-east-1"),
        )
        require(
            "domain_name",
            "string",
            "Host name served by CloudFront.",
            "www.example.com",
            "www.example.com",
        )
    if services:
        require(
            "images",
            "map(string)",
            "Container image per service node id.",
            {s: "ACCOUNT.dkr.ecr.REGION.amazonaws.com/app:TAG" for s in services},
            {s: "public.ecr.aws/docker/library/busybox:1.37" for s in services},
        )
    if obs is None:
        require("alert_email", "string", "Address for alarms.", "ops@example.com", "a@b.co")

    locals_text = [
        "locals {",
        "  tags = {",
        "    project     = " + to_hcl(ir.project.name),
        "    environment = var.environment",
        "    owner       = var.owner",
        "    cost_center = var.cost_center",
        '    managed_by  = "terraform"',
        "  }",
    ]
    for module in used:
        for map_name in MAP_NAMES.get(module, []):
            entry = maps[map_name]
            locals_text.append("")
            locals_text.append(f"  {map_name} = {to_hcl(entry.values, 1, comments=entry.comments)}")
    if has["network"]:
        network = d.of("network")[0]
        nat = next(iter(d.of("nat_egress")), None)
        locals_text.append(f"\n  # ir node: {network.id}")
        locals_text.append(f"  vpc_cidr = {to_hcl(d.props(network)['cidr'])}")
        if nat:
            locals_text.append(f"\n  # ir node: {nat.id}")
        nat_value = {"per_zone": d.props(nat)["per_zone"]} if nat else None
        locals_text.append(f"  nat = {to_hcl(nat_value, 1)}")
        for firewall in d.of("firewall_rules"):
            locals_text.append(f"\n  # ir node: {firewall.id}")
            locals_text.append(
                "  # Its rules are sg_rules and public_ingress above, from the edges."
            )
    if observability:
        locals_text.append(f"\n  # ir node: {observability.id}")
        locals_text.append(f"  alert_email = {to_hcl(obs['alert_email'])}" if obs else "")
    locals_text.append("}\n")

    def local(*names: str) -> dict[str, Any]:
        return {n: Expr(f"local.{n}") for n in names}

    common = {"name": Expr("var.name")}
    kms = {"kms_key_arn": Expr("module.security.kms_key_arn")}
    logs = {"log_retention_days": retention}
    calls: list[str] = []
    calls.append(
        _module(
            "security",
            common
            | {"log_retention_days": retention, "autoscaling": bool(maps["vm_groups"].values)}
            | local(*MAP_NAMES["security"]),
        )
    )
    if has["network"]:
        calls.append(
            _module(
                "network",
                common
                | kms
                | logs
                | {"zones": zones}
                | local("vpc_cidr", "nat", *MAP_NAMES["network"]),
            )
        )
    if has["data"]:
        calls.append(
            _module(
                "data",
                common
                | kms
                | {"log_bucket_id": Expr("module.security.log_bucket_id")}
                | local(*MAP_NAMES["data"]),
            )
        )
    if has["compute"]:
        calls.append(
            _module(
                "compute",
                common
                | kms
                | logs
                | {"environment": Expr("var.environment"), "tags": Expr("local.tags")}
                | local(*MAP_NAMES["compute"]),
            )
        )
    if has["edge"]:
        edge_args: dict[str, Any] = (
            common
            | kms
            | logs
            | {
                "account_id": Expr("data.aws_caller_identity.current.account_id"),
                "log_bucket_id": Expr("module.security.log_bucket_id"),
                "log_bucket_domain_name": Expr("module.security.log_bucket_domain_name"),
            }
        )
        if has_lb:
            edge_args["vpc_id"] = Expr("module.network.vpc_id")
            edge_args["certificate_arn"] = Expr("var.certificate_arn")
        if has_cdn:
            edge_args["cdn_certificate_arn"] = Expr("var.cdn_certificate_arn")
            edge_args["domain_name"] = Expr("var.domain_name")
        calls.append(
            _module(
                "edge",
                edge_args | local(*MAP_NAMES["edge"]),
                "\n  providers = {\n    aws        = aws\n    aws.global = aws.global\n  }\n",
            )
        )
    budget = ir.requirements.budget_monthly_usd
    obs_args: dict[str, Any] = (
        common
        | kms
        | logs
        | {
            "log_bucket_id": Expr("module.security.log_bucket_id"),
            "alert_email": Expr("local.alert_email" if obs else "var.alert_email"),
            "monthly_budget_usd": float(budget) if budget else None,
        }
    )
    if has_lb:
        obs_args["load_balancer_arn_suffixes"] = Expr("module.edge.load_balancer_arn_suffixes")
    if maps["vm_groups"].values:
        obs_args["autoscaling_group_names"] = Expr("module.compute.autoscaling_group_names")
    if maps["sql_databases"].values:
        obs_args["database_identifiers"] = Expr("module.data.sql_identifiers")
    calls.append(_module("observability", obs_args))

    main = "\n".join(calls)
    if has["edge"]:
        main = 'data "aws_caller_identity" "current" {}\n\n' + main

    outputs = [
        _output("log_bucket", "Central log bucket.", "module.security.log_bucket_id"),
        _output("role_arns", "Workload roles by node id.", "module.security.role_arns"),
    ]
    for present, out_name, description, value in (
        (maps["vm_groups"].values, "autoscaling_group_names", "For Ansible inventory.",
         "module.compute.autoscaling_group_names"),
        (maps["vms"].values, "instance_ids", "For Ansible and Session Manager.",
         "module.compute.instance_ids"),
        (maps["sql_databases"].values, "database_endpoints", "Database endpoints.",
         "module.data.sql_endpoints"),
        (has_lb, "load_balancer_dns_names", "Load balancer names.",
         "module.edge.load_balancer_dns_names"),
        (maps["apis"].values, "api_endpoints", "API endpoints.", "module.edge.api_endpoints"),
        (has_cdn, "cdn_domain_names", "CloudFront names.", "module.edge.cdn_domain_names"),
        (maps["clusters"].values, "cluster_names", "EKS clusters.",
         "module.compute.cluster_names"),
    ):  # fmt: skip
        if present:
            outputs.append(_output(out_name, description, value))

    providers = ["aws"]
    if maps["caches"].values:
        providers.append("random")
    if maps["functions"].values:
        providers.append("archive")
    # Child modules declare their providers, so the root pins every one that a module uses.
    for module in used:
        providers += [p for p in MODULE_PROVIDERS.get(module, []) if p not in providers]

    default_tags = "\n\n  default_tags {\n    tags = local.tags\n  }\n}\n"
    provider_blocks = 'provider "aws" {\n  region = var.region' + default_tags
    if has["edge"] or needs_global:
        provider_blocks += (
            "\n# CloudFront certificates and web ACLs live in us-east-1.\n"
            'provider "aws" {\n  alias  = "global"\n  region = "us-east-1"' + default_tags
        )

    env = f"infra/envs/{environment}"
    files = {
        f"{env}/main.tf": main,
        f"{env}/locals.tf": "\n".join(locals_text),
        f"{env}/variables.tf": "\n".join(variables),
        f"{env}/outputs.tf": "\n".join(outputs),
        f"{env}/providers.tf": provider_blocks,
        f"{env}/versions.tf": _required_providers(providers),
        f"{env}/backend.tf": (
            "# Supply the bucket from the bootstrap output:\n"
            '#   terraform init -backend-config="bucket=NAME" -backend-config="region=REGION"\n'
            'terraform {\n  backend "s3" {\n'
            f"    key          = {to_hcl(f'{name}/terraform.tfstate')}\n"
            "    encrypt      = true\n    use_lockfile = true\n  }\n}\n"
        ),
        f"{env}/terraform.tfvars.example": "\n".join(tfvars) + "\n",
        f"{env}/tests/plan.tftest.hcl": _tests(d, maps, mock_vars, region, has["edge"]),
    }

    templates = catalog.root / "templates" / "aws"
    for module in used:
        for path in sorted((templates / "modules" / module).glob("*.tf")):
            text = path.read_text("utf-8")
            if module == "data":
                lifecycle = (
                    "\n  lifecycle {\n    prevent_destroy = true\n  }"
                    if environment == "prod"
                    else ""
                )
                text = text.replace("\n  # stateful", lifecycle)
            files[f"infra/modules/{module}/{path.name}"] = text
        files[f"infra/modules/{module}/versions.tf"] = _required_providers(
            MODULE_PROVIDERS.get(module, ["aws"]), aliases=module == "edge"
        )
        files[f"infra/modules/{module}/README.md"] = (
            f"# {module}\n\nInputs are described in `variables.tf`, outputs in `outputs.tf`.\n"
        )

    files["infra/bootstrap/main.tf"] = (templates / "bootstrap" / "main.tf").read_text("utf-8")
    files["infra/bootstrap/variables.tf"] = "\n".join(
        [
            _variable("name", "string", "Prefix for the state bucket.", name),
            _variable("region", "string", "Region of the state bucket.", region),
        ]
    )
    files["infra/bootstrap/outputs.tf"] = _output(
        "state_bucket", "Pass this to terraform init.", "aws_s3_bucket.state.id"
    )
    files["infra/bootstrap/versions.tf"] = (
        _required_providers(["aws"]) + '\nprovider "aws" {\n  region = var.region\n}\n'
    )
    files.update(_support_files(ir, name, region, environment, catalog.version, templates))
    return dict(sorted(files.items()))


def _tests(
    d: _Design,
    maps: dict[str, _Map],
    mock_vars: dict[str, Any],
    region: str,
    has_edge: bool,
) -> str:
    """terraform test with mocked providers: checks counts and zones against the IR."""
    zones = d.ir.placement.zones
    data_mocks = {
        "aws_iam_policy_document": {"json": '{"Version":"2012-10-17","Statement":[]}'},
        "aws_availability_zones": {"names": [f"{region}a", f"{region}b", f"{region}c"]},
        "aws_caller_identity": {"account_id": "123456789012"},
        "aws_region": {"region": region},
        "aws_partition": {"partition": "aws"},
        "aws_ssm_parameter": {"value": "ami-00000000000000000"},
    }

    def mock(alias: str | None) -> str:
        head = 'mock_provider "aws" {\n' + (f'  alias = "{alias}"\n' if alias else "")
        body = "".join(
            f'\n  mock_data "{kind}" {{\n    defaults = {to_hcl(values, 2)}\n  }}\n'
            for kind, values in data_mocks.items()
        )
        return head + body + "}\n"

    parts = [mock(None)]
    if has_edge:
        parts.append(mock("global"))
    if maps["caches"].values:
        parts.append('mock_provider "random" {}\n')
    if maps["functions"].values:
        parts.append('mock_provider "archive" {}\n')

    asserts: list[tuple[str, str]] = []
    for tier in maps["subnet_tiers"].values:
        asserts.append(
            (
                f'length(module.network.subnet_ids["{tier}"]) == {zones}',
                f"{tier} spans {zones} zones",
            )
        )
    for map_name, expression, label in (
        ("vm_groups", "module.compute.autoscaling_group_names", "auto scaling groups"),
        ("functions", "module.compute.function_names", "functions"),
        ("sql_databases", "module.data.sql_identifiers", "databases"),
        ("tables", "module.data.table_arns", "tables"),
        ("queues", "module.data.queue_arns", "queues"),
        ("load_balancers", "module.edge.target_group_arns", "target groups"),
        ("cdns", "module.edge.cdn_domain_names", "distributions"),
        ("workload_roles", "module.security.role_arns", "workload roles"),
    ):
        count = len(maps[map_name].values)
        if count:
            asserts.append((f"length({expression}) == {count}", f"expected {count} {label}"))

    variables = attributes([(k, to_hcl(v, 2)) for k, v in mock_vars.items()], 2)
    run = 'run "plan_matches_design" {\n  command = plan\n'
    if variables:
        run += f"\n  variables {{\n{variables}\n  }}\n"
    for condition, message in asserts:
        run += (
            f"\n  assert {{\n    condition     = {condition}\n"
            f"    error_message = {to_hcl(message)}\n  }}\n"
        )
    return "\n".join([*parts, run + "}\n"])


def _support_files(
    ir: ArchitectureIR,
    name: str,
    region: str,
    environment: str,
    catalog_version: str,
    templates: Path,
) -> dict[str, str]:
    readme = f"""# Infrastructure

Generated by CloudForge from catalog {catalog_version}.
Region `{region}`, environment `{environment}`.

## Apply

1. `cd bootstrap && terraform init && terraform apply` creates the state bucket (once).
2. `cd ../envs/{environment} && cp terraform.tfvars.example terraform.tfvars`, then fill it in.
3. `terraform init -backend-config="bucket=<state_bucket>" -backend-config="region={region}"`
4. `terraform plan -out tfplan`, review it, then `terraform apply tfplan`.

OpenTofu users run the same commands with `tofu`. Commit the `.terraform.lock.hcl` that init writes.

## Destroy

Databases have deletion protection, and in `prod` stateful resources have `prevent_destroy`.
Remove both deliberately before `terraform destroy`.

## Assumptions

- Certificates, DNS delegation and container images are supplied by you.
- Functions deploy a placeholder; publish application code from your delivery pipeline.
- Secret values are written outside Terraform.
- Kubernetes provisions the cluster only. Configure pod identity before pods call AWS services.

## Cost and availability

Not included yet. Treat this project as unpriced and without an availability estimate.
"""
    tflint = f"""plugin "terraform" {{
  enabled = true
  preset  = "recommended"
}}

plugin "aws" {{
  enabled = true
  version = "{TFLINT_AWS}"
  source  = "github.com/terraform-linters/tflint-ruleset-aws"
}}
"""
    workflow = f"""name: terraform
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
    precommit = """repos:
  - repo: local
    hooks:
      - id: terraform-fmt
        name: terraform fmt
        entry: terraform fmt -recursive
        language: system
        pass_filenames: false
"""
    return {
        "infra/README.md": readme,
        "infra/.tflint.hcl": tflint,
        "infra/.checkov.yaml": "framework:\n  - terraform\ncompact: true\nquiet: true\n",
        "infra/.pre-commit-config.yaml": precommit,
        "infra/.gitignore": "\n".join(
            [
                ".terraform/",
                "*.tfstate",
                "*.tfstate.*",
                "*.tfplan",
                "tfplan",
                "terraform.tfvars",
                "",
            ]
        ),
        "infra/.github/workflows/terraform.yml": workflow,
    }
