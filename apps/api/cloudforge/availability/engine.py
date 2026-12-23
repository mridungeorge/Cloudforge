"""Walk each request path, multiply published SLA figures, and check recovery targets."""

from collections.abc import Iterable, Mapping
from datetime import date
from decimal import ROUND_DOWN, ROUND_UP, Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import INTERNET, ArchitectureIR, Node
from cloudforge.ir.ops import OpError, OpList, apply_ops
from cloudforge.pricing.engine import estimate
from cloudforge.pricing.models import PriceBook

MINUTES_PER_MONTH = Decimal(43800)
CAVEAT = (
    "An SLA is a service-credit threshold. Real availability also depends on application design, "
    "deployments and operations."
)
# These do not serve requests, so they are never part of a request path.
NOT_ON_PATH = {"backup_policy", "observability", "workload_identity", "container_registry"}
MAX_PATHS = 50
MAX_CANDIDATES = 20
"""Single-node upgrades tried as options; each one re-evaluates the whole design."""


class Component(BaseModel):
    node_id: str
    kind: str
    availability_pct: Decimal | None
    sla_key: str | None = None
    configuration: str
    source_url: str | None = None
    basis: str | None = None


class PathResult(BaseModel):
    nodes: list[str]
    components: list[Component]
    composite_pct: Decimal | None
    downtime_minutes_month: Decimal | None
    weakest: str | None
    meets_target: bool | None
    # Brief section 11: the cheapest change that brings this path to the target, when it misses.
    cheapest_change: "Change | None" = None


class Change(BaseModel):
    description: str
    ops: list[dict[str, Any]]
    composite_pct: Decimal
    extra_usd_month: Decimal | None
    meets_target: bool


class RecoveryCheck(BaseModel):
    node_id: str
    kind: str
    rpo_minutes: int | None
    rpo_met: bool | None
    mechanism: str
    source_url: str | None = None


class Availability(BaseModel):
    cloud: str = "aws"
    target_pct: Decimal | None
    composite_pct: Decimal | None
    downtime_minutes_month: Decimal | None
    meets_target: bool | None
    paths: list[PathResult]
    cheapest_change: Change | None
    recovery: list[RecoveryCheck]
    rto_met: bool | None
    single_points_of_failure: list[dict[str, str]]
    sla_checked_on: date
    notes: list[str]
    caveat: str = CAVEAT


@lru_cache
def load_sla(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text("utf-8"))
    return data


def serial(values: Iterable[Decimal]) -> Decimal:
    """All values are fractions from 0 to 1."""
    result = Decimal(1)
    for value in values:
        result *= value
    return result


def parallel(values: Iterable[Decimal]) -> Decimal:
    """Independent copies in separate regions only (brief section 11)."""
    return Decimal(1) - serial(Decimal(1) - v for v in values)


def downtime_minutes(pct: Decimal) -> Decimal:
    # Rounded up: the downtime allowed is never shown lower than it is.
    return ((Decimal(100) - pct) / 100 * MINUTES_PER_MONTH).quantize(Decimal("0.1"), ROUND_UP)


# On Azure a firewall is a policy on Front Door or Application Gateway, not a hop of its own.
PART_OF_ANOTHER = {"azure": {"waf"}}


def azure_sla_key(node: Node, ir: ArchitectureIR, catalog: Catalog) -> str | None:
    p = catalog.resolve_props(node.kind, node.props)
    multi = ir.placement.zones > 1
    match node.kind:
        case "vm_group":
            return "vm_multi_az" if multi and p["min_instances"] > 1 else "vm_single"
        case "vm_single":
            return "vm_single"
        case "sql_database":
            return "sql_ha" if p["multi_zone"] and multi else "sql_single"
        case "cache":
            return "redis_zone" if p["multi_zone"] and multi else "redis_single"
        case "load_balancer_http":
            return "app_gateway" if multi else None
    return {
        "container_service": "container_apps",
        "cdn": "front_door",
        "dns_zone": "dns",
        "api_gateway": "api_management",
        "function": "functions_flex",
        "nosql_database": "cosmos_serverless",
        "object_storage": "blob_hot",
        "event_stream": "event_hubs",
        "vpn_connection": "vpn_gateway",
        "shared_files": "azure_files",
        "workflow": "logic_apps",
        "event_bus": "event_grid",
        "ai_model": "foundry_claude",
        "search_index": "ai_search",
        "data_warehouse": "fabric",
        "user_directory": "external_id",
        "queue": "service_bus",
        "pubsub_topic": "service_bus",
        "secrets": "key_vault",
        "kms_key": "key_vault",
        "nat_egress": "nat_gateway",
    }.get(node.kind)


def gcp_sla_key(node: Node, ir: ArchitectureIR, catalog: Catalog) -> str | None:
    """The figure for what the GCP generator deploys for each kind."""
    p = catalog.resolve_props(node.kind, node.props)
    multi = ir.placement.zones > 1
    match node.kind:
        case "vm_group":  # a regional managed instance group across the design's zones
            return "compute_multi_zone" if multi and p["min_instances"] > 1 else "compute_single"
        case "vm_single":  # e2 machine types, so never the memory-optimized figure
            return "compute_single"
        case "kubernetes":  # node pools across the design's zones serve the requests
            return "compute_multi_zone" if multi and p["min_nodes"] > 1 else "compute_single"
        case "sql_database":
            return "cloud_sql_ha" if p["multi_zone"] and multi else "cloud_sql_zonal"
        case "cache":
            return "redis_standard" if p["multi_zone"] and multi else "redis_basic"
    return {
        "load_balancer_http": "load_balancing",
        "container_service": "cloud_run",
        "function": "cloud_run_functions",
        "nosql_database": "firestore_regional",
        "object_storage": "storage_regional",
        "static_site": "storage_regional",
        "event_stream": "pubsub",
        "vpn_connection": "classic_vpn",
        "shared_files": "filestore_regional",
        "workflow": "workflows",
        "event_bus": "eventarc",
        "ai_model": "claude_models",
        "data_warehouse": "bigquery",
        "user_directory": "identity_platform",
        "queue": "pubsub",
        "pubsub_topic": "pubsub",
        "cdn": "cloud_cdn",
        "waf": "cloud_armor",
        "dns_zone": "cloud_dns",
        "api_gateway": "api_gateway",
        "secrets": "secret_manager",
        "kms_key": "cloud_kms",
        "nat_egress": "cloud_nat",
    }.get(node.kind)


def sla_key(node: Node, ir: ArchitectureIR, catalog: Catalog, cloud: str = "aws") -> str | None:
    if cloud == "azure":
        return azure_sla_key(node, ir, catalog)
    if cloud == "gcp":
        return gcp_sla_key(node, ir, catalog)
    p = catalog.resolve_props(node.kind, node.props)
    multi = ir.placement.zones > 1
    match node.kind:
        case "vm_group":
            return "ec2_multi_az" if multi and p["min_instances"] > 1 else "ec2_instance"
        case "vm_single":
            return "ec2_instance"
        case "kubernetes":
            return "ec2_multi_az" if multi and p["min_nodes"] > 1 else "ec2_instance"
        case "container_service":
            return "ecs_multi_az" if multi and p["min_instances"] > 1 else "ecs_single"
        case "sql_database":
            return "rds_multi_az" if p["multi_zone"] and multi else "rds_single"
        case "cache":
            return "elasticache_multi_az" if p["multi_zone"] and multi else "elasticache_single"
        case "load_balancer_http":
            return "elb_multi_az" if multi else None
        case "search_index":
            return "opensearch_multi_az" if multi and p["copies"] > 1 else None
    return {
        "cdn": "cloudfront",
        "dns_zone": "route53",
        "api_gateway": "api_gateway",
        "function": "lambda",
        "nosql_database": "dynamodb",
        "object_storage": "s3_standard",
        "static_site": "s3_standard",
        "event_stream": "kinesis",
        "vpn_connection": "site_to_site_vpn",
        "shared_files": "efs_standard",
        "workflow": "step_functions",
        "event_bus": "eventbridge",
        "ai_model": "bedrock",
        "data_warehouse": "redshift_serverless",
        "user_directory": "cognito",
        "queue": "sqs",
        "pubsub_topic": "sns",
        "secrets": "secrets_manager",
        "kms_key": "kms",
        "waf": "waf",
        "nat_egress": "nat_gateway",
    }.get(node.kind)


def request_paths(ir: ArchitectureIR) -> list[list[str]]:
    nodes = {n.id: n for n in ir.nodes}
    out: dict[str, list[str]] = {}
    incoming: set[str] = set()
    entries: list[str] = []
    for edge in ir.edges:
        if edge.from_ == INTERNET:
            entries.append(edge.to)
            continue
        if nodes[edge.from_].kind in NOT_ON_PATH or nodes[edge.to].kind in NOT_ON_PATH:
            continue
        out.setdefault(edge.from_, []).append(edge.to)
        incoming.add(edge.to)
    dns = {n.id for n in ir.nodes if n.kind == "dns_zone"}
    if not entries:
        entries = [n for n in out if n not in incoming and n not in dns]

    paths: list[list[str]] = []

    def walk(trail: list[str]) -> None:
        if len(paths) >= MAX_PATHS:
            return
        following = [n for n in out.get(trail[-1], []) if n not in trail]
        if not following:
            paths.append(trail)
        for node in following:
            walk([*trail, node])

    for entry in dict.fromkeys(entries):
        walk([entry])
    # A name must resolve before a request can arrive, so DNS in front of a path is part of it.
    for path in paths:
        for zone in dns:
            if zone not in path and any(t in path for t in out.get(zone, [])):
                path.insert(0, zone)
    return paths


def _component(
    node: Node, ir: ArchitectureIR, catalog: Catalog, sla: Mapping[str, Any]
) -> Component:
    key = sla_key(node, ir, catalog, sla["cloud"])
    entry = sla["services"].get(key) if key else None
    if entry is None:
        reason = sla.get("without_figure", {}).get(key, "no SLA")
        return Component(
            node_id=node.id, kind=node.kind, availability_pct=None, configuration=reason
        )
    return Component(
        node_id=node.id,
        kind=node.kind,
        availability_pct=Decimal(entry["pct"]),
        sla_key=key,
        configuration=entry["applies"],
        source_url=entry["url"],
        basis=entry["basis"],
    )


# Services the generator always puts in front of a static site, though none is drawn: on AWS a
# private bucket is served through CloudFront (added when no CDN is drawn before it), and on
# Google Cloud the site module serves the bucket through a global load balancer with Cloud CDN.
IMPLIED: dict[str, list[tuple[str, str, bool]]] = {
    # cloud: [(sla key, kind, skipped when a CDN is drawn earlier on the path)]
    "aws": [("cloudfront", "cdn", True)],
    "gcp": [("load_balancing", "load_balancer_http", False), ("cloud_cdn", "cdn", True)],
}


def _implied(node: Node, earlier: list[Node], sla: Mapping[str, Any]) -> list[Component]:
    """The hops a static site gets from the generator, each with its published figure."""
    if node.kind != "static_site":
        return []
    drawn_cdn = any(n.kind == "cdn" for n in earlier)
    found = []
    for key, kind, needs_no_cdn in IMPLIED.get(sla["cloud"], []):
        if needs_no_cdn and drawn_cdn:
            continue
        entry = sla["services"][key]
        found.append(
            Component(
                node_id=node.id,
                kind=kind,
                availability_pct=Decimal(entry["pct"]),
                sla_key=key,
                configuration=f"{entry['applies']}, deployed in front of the static site",
                source_url=entry["url"],
                basis=entry["basis"],
            )
        )
    return found


def _paths(ir: ArchitectureIR, catalog: Catalog, sla: Mapping[str, Any]) -> list[PathResult]:
    nodes = {n.id: n for n in ir.nodes}
    target = ir.requirements.availability_target_pct
    results = []
    for path in request_paths(ir):
        skip = PART_OF_ANOTHER.get(sla["cloud"], set())
        parts = []
        for index, node_id in enumerate(path):
            if nodes[node_id].kind in skip:
                continue
            earlier = [nodes[i] for i in path[:index]]
            parts += _implied(nodes[node_id], earlier, sla)
            parts.append(_component(nodes[node_id], ir, catalog, sla))
        values = [c.availability_pct for c in parts]
        composite: Decimal | None = None
        weakest = None
        if all(v is not None for v in values):
            product = serial(v / 100 for v in values if v is not None) * 100
            # Round down: a floor must never be overstated.
            composite = product.quantize(Decimal("0.001"), ROUND_DOWN)
            weakest = min(parts, key=lambda c: c.availability_pct or Decimal(0)).node_id
        else:
            weakest = next(c.node_id for c in parts if c.availability_pct is None)
        results.append(
            PathResult(
                nodes=path,
                components=parts,
                composite_pct=composite,
                downtime_minutes_month=None if composite is None else downtime_minutes(composite),
                weakest=weakest,
                meets_target=None
                if composite is None or target is None
                else composite >= Decimal(str(target)),
            )
        )
    return results


def _worst(paths: list[PathResult]) -> Decimal | None:
    """The design is only as good as its worst path; any unknown path makes it unknown."""
    values = [p.composite_pct for p in paths]
    if not values or any(v is None for v in values):
        return None
    return min(v for v in values if v is not None)


def _candidates(ir: ArchitectureIR, catalog: Catalog) -> list[tuple[str, list[dict[str, Any]]]]:
    found: list[tuple[str, list[dict[str, Any]]]] = []
    upgrades = []

    def update(node: Node, description: str, **props: Any) -> None:
        upgrades.append((description, {"op": "update_node", "id": node.id, "props": props}))

    for node in ir.nodes:
        p = catalog.resolve_props(node.kind, node.props)
        if node.kind in ("vm_group", "container_service") and p["min_instances"] < 2:
            update(
                node,
                f"run at least two instances of {node.id}",
                min_instances=2,
                max_instances=max(2, p["max_instances"]),
            )
        if node.kind == "kubernetes" and p["min_nodes"] < 2:
            update(node, f"run at least two nodes in {node.id}", min_nodes=2,
                   max_nodes=max(2, p["max_nodes"]))  # fmt: skip
        if node.kind in ("sql_database", "cache") and not p["multi_zone"]:
            update(node, f"make {node.id} multi-zone", multi_zone=True)
    singles = upgrades
    if len(singles) > MAX_CANDIDATES:  # bound the work on very large designs
        on_path = {n for path in request_paths(ir) for n in path}
        singles = [u for u in upgrades if u[1]["id"] in on_path][:MAX_CANDIDATES]
    for description, op in singles:
        found.append((description, [op]))
    if ir.placement.zones < 2:
        found.append(("use two zones", [{"op": "set_placement", "patch": {"zones": 2}}]))
    if len(upgrades) > 1 or (upgrades and ir.placement.zones < 2):
        ops = [op for _, op in upgrades]
        if ir.placement.zones < 2:
            ops.append({"op": "set_placement", "patch": {"zones": 2}})
        found.append(("apply every redundancy upgrade", ops))
    return found


def _options(
    ir: ArchitectureIR, catalog: Catalog, sla: Mapping[str, Any], book: PriceBook | None
) -> list[tuple[Change, list[PathResult]]]:
    """Every candidate change, applied once: its design-wide result and its paths after it."""
    target = Decimal(str(ir.requirements.availability_target_pct))
    base = estimate(ir, catalog, book, with_range=False) if book else None
    options = []
    for description, ops in _candidates(ir, catalog):
        try:
            changed = apply_ops(ir, OpList.validate_python(ops), catalog)
        except OpError:
            continue
        paths = _paths(changed, catalog, sla)
        composite = _worst(paths)
        if composite is None:
            continue
        extra = None
        if base is not None and book is not None:
            after = estimate(changed, catalog, book, with_range=False)
            if base.complete and after.complete:
                extra = after.totals.on_demand - base.totals.on_demand
        change = Change(
            description=description,
            ops=ops,
            composite_pct=composite,
            extra_usd_month=extra,
            meets_target=composite >= target,
        )
        options.append((change, paths))
    return options


def _pick(found: list[Change]) -> Change | None:
    """The cheapest change that meets the target; failing that, the one that gets closest."""
    meeting = [o for o in found if o.meets_target]
    if meeting:
        return min(meeting, key=lambda o: (o.extra_usd_month is None, o.extra_usd_month or 0))
    return max(found, key=lambda o: o.composite_pct) if found else None


def _cheapest(options: list[tuple[Change, list[PathResult]]], current: Decimal) -> Change | None:
    return _pick([change for change, _ in options if change.composite_pct > current])


def _per_path(
    paths: list[PathResult], options: list[tuple[Change, list[PathResult]]], target: Decimal
) -> list[PathResult]:
    """Each path that misses the target gets the cheapest change judged on that path alone."""
    results = []
    for path in paths:
        if path.meets_target is not False or path.composite_pct is None:
            results.append(path)
            continue
        found = []
        for change, after in options:
            same = next((p for p in after if p.nodes == path.nodes), None)
            if (
                same is None
                or same.composite_pct is None
                or same.composite_pct <= path.composite_pct
            ):
                continue
            found.append(
                change.model_copy(
                    update={"composite_pct": same.composite_pct,
                            "meets_target": same.composite_pct >= target}
                )
            )  # fmt: skip
        results.append(path.model_copy(update={"cheapest_change": _pick(found)}))
    return results


def _recovery(ir: ArchitectureIR, catalog: Catalog, sla: Mapping[str, Any]) -> list[RecoveryCheck]:
    target = ir.requirements.rpo_minutes
    recovery = sla["recovery"]
    checks = []
    for node in ir.nodes:
        if node.kind not in ("sql_database", "nosql_database", "object_storage", "vm_single"):
            continue
        p = catalog.resolve_props(node.kind, node.props)
        policies = [
            catalog.resolve_props("backup_policy", s.props)
            for e in ir.edges
            if e.to == node.id
            for s in ir.nodes
            if s.id == e.from_ and s.kind == "backup_policy"
        ]
        options: list[tuple[int, str, str | None]] = []
        if sla["cloud"] == "azure":
            engine = p.get("engine", "postgresql")
            names = {"sql_database": f"{engine}_pitr", "nosql_database": "cosmos_pitr"}
        elif sla["cloud"] == "gcp":  # Cloud SQL states no recovery point objective
            names = {"nosql_database": "firestore_pitr"}
        else:
            names = {"sql_database": "rds_pitr", "nosql_database": "dynamodb_pitr"}
        pitr = names.get(node.kind)
        if pitr and pitr in recovery and p["point_in_time_recovery"]:
            options.append(
                (recovery[pitr]["rpo_minutes"], "point-in-time recovery", recovery[pitr]["url"])
            )
        for policy in policies:
            hourly = policy["frequency"] == "hourly"
            options.append((60 if hourly else 1440, f"{policy['frequency']} backups", None))
        if node.kind == "sql_database":
            options.append((1440, "daily automated snapshot", None))
        best = min(options, key=lambda o: o[0], default=None)
        checks.append(
            RecoveryCheck(
                node_id=node.id,
                kind=node.kind,
                rpo_minutes=best[0] if best else None,
                rpo_met=None if target is None else bool(best and best[0] <= target),
                mechanism=best[1] if best else "none",
                source_url=best[2] if best else None,
            )
        )
    return checks


def _single_points(ir: ArchitectureIR, catalog: Catalog, cloud: str) -> list[dict[str, str]]:
    on_path = {n for path in request_paths(ir) for n in path}
    found = []
    if ir.placement.zones < 2:
        found.append({"node_id": "", "reason": "the whole design runs in one zone"})
    for node in ir.nodes:
        p = catalog.resolve_props(node.kind, node.props)
        reason = None
        # The Azure generator always creates one NAT gateway for the network. Cloud NAT on
        # Google Cloud is a regional managed service with no gateway in a single zone.
        shared_nat = cloud == "azure" or (cloud == "aws" and not p.get("per_zone", True))
        if node.kind == "nat_egress" and shared_nat and ir.placement.zones > 1:
            reason = "one NAT gateway serves every zone"
        elif node.id in on_path:
            if node.kind == "vm_single":
                reason = "a single virtual machine"
            elif node.kind in ("vm_group", "container_service") and p["min_instances"] < 2:
                reason = "can run as one instance"
            elif node.kind == "kubernetes" and p["min_nodes"] < 2:
                reason = "can run on one node"
            elif node.kind in ("sql_database", "cache") and not p["multi_zone"]:
                reason = "runs in one zone"
        if reason:
            found.append({"node_id": node.id, "reason": reason})
    return found


def assess(
    ir: ArchitectureIR, catalog: Catalog, book: PriceBook | None = None, cloud: str = "aws"
) -> Availability:
    cloud = book.cloud if book else cloud
    sla = load_sla(catalog.root / "sla" / f"{cloud}.yaml")
    paths = _paths(ir, catalog, sla)
    composite = _worst(paths)
    region = catalog.regions.get(ir.placement.primary_region)
    zoneless = region is not None and cloud in region.no_zones and ir.placement.zones >= 2
    if zoneless:  # a zone-redundant figure cannot be met where the cloud has no zones
        composite = None
    target = ir.requirements.availability_target_pct
    target_pct = None if target is None else Decimal(str(target))
    meets = None if composite is None or target_pct is None else composite >= target_pct
    options = _options(ir, catalog, sla, book) if target_pct is not None and (
        meets is False or any(p.meets_target is False for p in paths)
    ) else []  # fmt: skip
    if target_pct is not None:
        paths = _per_path(paths, options, target_pct)
    rto = ir.requirements.rto_minutes
    floor = sla["recovery"]["rto_floor_minutes"][ir.placement.dr_strategy]
    notes = ["Redundancy inside one region is already part of each published figure."]
    if cloud == "azure" and any(n.kind == "waf" for n in ir.nodes):
        notes.append("The firewall is a policy on Front Door or the gateway, so it adds no hop.")
    if cloud == "gcp" and any(n.kind in ("waf", "cdn") for n in ir.nodes):
        notes.append(
            "Cloud Armor and Cloud CDN run on the load balancer but publish their own figures, "
            "so each counts as a hop; that can only lower the result."
        )
    if ir.placement.dr_region:
        notes.append("A second region is not generated, so no parallel credit is given for it.")
    if not paths:
        notes.append("No request path was found. Connect the entry point to the components.")
    if zoneless and region is not None:
        notes.append(f"{cloud.upper()} has no availability zones in {region.title}, so the "
                     "multi-zone figures do not apply and the design cannot spread across zones "
                     "there. Choose another region or one zone.")  # fmt: skip
    return Availability(
        cloud=cloud,
        target_pct=target_pct,
        composite_pct=composite,
        downtime_minutes_month=None if composite is None else downtime_minutes(composite),
        meets_target=meets,
        paths=paths,
        cheapest_change=_cheapest(options, composite)
        if composite is not None and meets is False
        else None,
        recovery=_recovery(ir, catalog, sla),
        rto_met=None if rto is None else rto >= floor,
        single_points_of_failure=_single_points(ir, catalog, cloud),
        sla_checked_on=sla["checked_on"],
        notes=notes,
    )
