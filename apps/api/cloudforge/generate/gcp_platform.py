"""Google Cloud mapping for networks, databases, containers, machines and load balancing."""

import ipaddress
import math
from typing import Any

from cloudforge.catalog.sizes import SizeError, cloud_run_limits, cloud_sql_tier, instance_size
from cloudforge.generate.common import Design, GenerationError, Map
from cloudforge.ir.models import Edge, Node

# Ranges Google's load balancers and health checks connect from.
BALANCER_RANGES = ["130.211.0.0/22", "35.191.0.0/16"]
IAP_RANGE = "35.235.240.0/20"
DATABASE_VERSIONS = {"postgresql": "POSTGRES_17", "mysql": "MYSQL_8_4"}
MAX_RETAINED_BACKUPS = 365
MAX_REDIS_GB = 300
MIN_BOOT_DISK_GB = 10
ZONE_LETTERS = "abc"


def tag(node_id: str) -> str:
    return node_id.replace("_", "-")


def _subnet(d: Design, node: Node) -> str | None:
    parent = d.nodes.get(node.parent) if node.parent else None
    return parent.id if parent and parent.kind == "subnet_tier" else None


def _required_subnet(d: Design, node: Node) -> str:
    subnet = _subnet(d, node)
    if subnet is None:
        raise GenerationError(f"{node.id}: put it in a subnet tier")
    return subnet


def _network_required(d: Design, node: Node) -> None:
    if not d.of("network"):
        raise GenerationError(f"{node.id}: {node.kind} needs a network in the design")


def network(d: Design, maps: dict[str, Map]) -> None:
    networks = d.of("network")
    if not networks:
        return
    if len(networks) > 1:
        raise GenerationError("more than one network is not built for Google Cloud yet")
    block = ipaddress.ip_network(d.props(networks[0])["cidr"])
    tiers = d.of("subnet_tier")
    prefix = block.prefixlen + 4
    if prefix > 29:
        raise GenerationError(f"{networks[0].id}: {block} is too small to split into subnets")
    for node, subnet in zip(tiers, block.subnets(new_prefix=prefix), strict=False):
        maps["subnets"].add(node.id, {"cidr": str(subnet)})


def databases(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    zones = d.ir.placement.zones
    for node in d.of("sql_database"):
        _network_required(d, node)
        p = d.props(node)
        try:
            tier = cloud_sql_tier(node.id, p["vcpu"], p["memory_gb"])
        except SizeError as error:
            raise GenerationError(str(error)) from error
        days = p["backup_retention_days"]
        for _, policy in d.into(node.id, "backup_policy"):
            assert policy is not None
            asked = d.props(policy)["retention_days"]
            days = max(days, min(asked, MAX_RETAINED_BACKUPS))
            if asked > MAX_RETAINED_BACKUPS:
                gaps.append(
                    f"`{policy.id}` asks to keep `{node.id}` backups for {asked} days. This "
                    f"generator keeps at most {MAX_RETAINED_BACKUPS} daily backups."
                )
            if d.props(policy)["frequency"] == "hourly":
                gaps.append(
                    f"`{policy.id}` asks for hourly backups. Cloud SQL takes a daily backup of "
                    f"`{node.id}`; point-in-time recovery covers the time between."
                )
        maps["sql_databases"].add(
            node.id,
            {
                "database_version": DATABASE_VERSIONS[p["engine"]],
                "tier": tier,
                "storage_gb": p["storage_gb"],
                "multi_zone": p["multi_zone"] and zones > 1,
                "retained_backups": days,
                "point_in_time_recovery": p["point_in_time_recovery"],
            },
        )
    for node in d.of("cache"):
        _network_required(d, node)
        p = d.props(node)
        memory = max(1, math.ceil(p["memory_gb"]))
        if memory > MAX_REDIS_GB:
            raise GenerationError(f"{node.id}: Memorystore for Redis stops at {MAX_REDIS_GB} GB")
        maps["caches"].add(
            node.id,
            {"memory_gb": memory, "high_availability": p["multi_zone"] and zones > 1},
        )
        gaps.append(
            f"`{node.id}` requires an AUTH string and TLS. The string is not copied anywhere; "
            "read it with `gcloud redis instances get-auth-string` and give it to the app."
        )


def stores(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    for node in d.of("object_storage"):
        p = d.props(node)
        maps["buckets"].add(
            node.id,
            {
                "versioning": p["versioning"],
                "noncurrent_expiry_days": p["noncurrent_expiry_days"],
            },
        )
    for node in d.of("pubsub_topic"):
        maps["topics"].add(node.id, {})
        for _, target in d.out(node.id):
            if target.kind != "queue":
                raise GenerationError(
                    f"{node.id} -> {target.id}: put a queue between a topic and its consumer"
                )
    for node in d.of("kms_key"):
        maps["kms_keys"].add(
            node.id, {"deletion_window_days": d.props(node)["deletion_window_days"]}
        )
        gaps.append(
            f"`{node.id}` is created but not attached: services use Google-managed encryption keys."
        )


def containers(d: Design, maps: dict[str, Map], settings: Any) -> None:
    for node in d.of("container_service"):
        p = d.props(node)
        try:
            cpu, memory = cloud_run_limits(node.id, p["vcpu"], p["memory_gb"])
        except SizeError as error:
            raise GenerationError(str(error)) from error
        maps["services"].add(
            node.id,
            {
                "cpu": cpu,
                "memory": memory,
                "container_port": p["container_port"],
                "min_instances": p["min_instances"],
                "max_instances": p["max_instances"],
                "behind_load_balancer": bool(d.into(node.id, "load_balancer_http")),
                "subnet": _subnet(d, node),
                "settings": settings(d, node),
            },
        )


def machines(d: Design, maps: dict[str, Map], region: str, gaps: list[str]) -> None:
    for node in d.of("vm_group"):
        _network_required(d, node)
        p = d.props(node)
        try:
            machine = instance_size(
                d.catalog.root, node, "compute", p["vcpu"], p["memory_gb"], "gcp"
            )
        except SizeError as error:
            raise GenerationError(str(error)) from error
        incoming = d.into(node.id, "load_balancer_http")
        if not incoming:
            raise GenerationError(
                f"{node.id}: virtual machines without a load balancer are not built "
                "for Google Cloud yet"
            )
        edge, balancer = incoming[0]
        assert balancer is not None
        maps["vm_groups"].add(
            node.id,
            {
                "machine_type": machine,
                "disk_gb": max(MIN_BOOT_DISK_GB, p["os_disk_gb"]),
                "min_instances": p["min_instances"],
                "max_instances": p["max_instances"],
                "port": edge.port,
                "protocol": _protocol(edge),
                "health_check_path": d.props(balancer)["health_check_path"],
                "subnet": _required_subnet(d, node),
                "zones": [f"{region}-{z}" for z in ZONE_LETTERS[: d.ir.placement.zones]],
            },
        )
        maps["firewall_rules"].add(
            f"{balancer.id}.{node.id}",
            {"source_ranges": BALANCER_RANGES, "target_tag": tag(node.id), "port": edge.port},
            f"ir edge: {balancer.id} -> {node.id}",
        )
        maps["firewall_rules"].add(
            f"session.{node.id}",
            {"source_ranges": [IAP_RANGE], "target_tag": tag(node.id), "port": 22},
            f"SSH to {node.id} through Identity-Aware Proxy only",
        )
        gaps.append(
            f"`{node.id}` machines are plain Ubuntu 24.04. Nothing listens on port {edge.port} "
            "until you run the Ansible project in `config/`, so health checks fail and the group "
            "keeps replacing machines until then."
        )


def _protocol(edge: Edge) -> str:
    if edge.protocol not in ("http", "https"):
        raise GenerationError(f"{edge.from_} -> {edge.to}: a load balancer speaks HTTP or HTTPS")
    return edge.protocol.upper()


def _balancer_for(d: Design, node: Node) -> Node:
    """Follow a WAF, CDN or DNS node's edges to the load balancer they front."""
    for _, target in d.out(node.id):
        if target.kind == "load_balancer_http":
            return target
        if target.kind == "cdn":
            return _balancer_for(d, target)
    raise GenerationError(f"{node.id}: on Google Cloud a {node.kind} must lead to a load balancer")


def balancers(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    waf: dict[str, Node] = {}
    cdn: dict[str, Node] = {}
    for kind, found in (("waf", waf), ("cdn", cdn)):
        for node in d.of(kind):
            found[_balancer_for(d, node).id] = node

    for node in d.of("load_balancer_http"):
        backends = d.out(node.id)
        if len(backends) != 1 or backends[0][1].kind not in ("container_service", "vm_group"):
            raise GenerationError(
                f"{node.id}: a load balancer needs exactly one container service or VM group"
            )
        edge, backend = backends[0]
        value: dict[str, Any] = {
            "backend": backend.id,
            "backend_kind": "vm_group" if backend.kind == "vm_group" else "service",
            "protocol": _protocol(edge),
            "rate_limit_per_5_min": None,
            "cache_seconds": None,
        }
        if node.id in waf:
            value["rate_limit_per_5_min"] = d.props(waf[node.id])["rate_limit_per_5_min"]
        if node.id in cdn:
            value["cache_seconds"] = d.props(cdn[node.id])["cache_seconds"]
            if node.id in waf:
                gaps.append(
                    f"`{waf[node.id].id}` is a policy on the backend of `{node.id}`. Responses "
                    "served from cache hits do not pass through it."
                )
        maps["load_balancers"].add(node.id, value)
        if backend.kind == "container_service":
            gaps.append(
                f"`{backend.id}` accepts traffic only from the load balancer or inside the "
                "project's network, so its Cloud Run invoker check is turned off."
            )

    for node in d.of("dns_zone"):
        maps["dns_zones"].add(
            node.id,
            {"domain": d.props(node)["domain"], "load_balancer": _balancer_for(d, node).id},
        )


def single_machines(d: Design, maps: dict[str, Map], region: str) -> None:
    for node in d.of("vm_single"):
        _network_required(d, node)
        if d.into(node.id, "load_balancer_http"):
            raise GenerationError(
                f"{node.id}: a load balancer in front of a single VM is not built yet"
            )
        p = d.props(node)
        try:
            machine = instance_size(
                d.catalog.root, node, "compute", p["vcpu"], p["memory_gb"], "gcp"
            )
        except SizeError as error:
            raise GenerationError(str(error)) from error
        maps["vms"].add(
            node.id,
            {
                "machine_type": machine,
                "disk_gb": max(MIN_BOOT_DISK_GB, p["os_disk_gb"]),
                "subnet": _required_subnet(d, node),
                "zone": f"{region}-{ZONE_LETTERS[0]}",
            },
        )
        maps["firewall_rules"].add(
            f"session.{node.id}",
            {"source_ranges": [IAP_RANGE], "target_tag": tag(node.id), "port": 22},
            f"SSH to {node.id} through Identity-Aware Proxy only",
        )


def clusters(d: Design, maps: dict[str, Map], region: str, gaps: list[str]) -> None:
    for node in d.of("kubernetes"):
        _network_required(d, node)
        subnet = _required_subnet(d, node)
        if d.props(d.nodes[subnet])["tier"] != "private" or not d.of("nat_egress"):
            raise GenerationError(
                f"{node.id}: a cluster needs a private subnet tier and NAT egress to pull images"
            )
        p = d.props(node)
        try:
            machine = instance_size(
                d.catalog.root, node, "compute", p["node_vcpu"], p["node_memory_gb"], "gcp"
            )
        except SizeError as error:
            raise GenerationError(str(error)) from error
        if p["min_nodes"] > p["max_nodes"]:
            raise GenerationError(f"{node.id}: min_nodes is above max_nodes")
        maps["clusters"].add(
            node.id,
            {
                "version": p["version"],
                "machine_type": machine,
                "min_nodes": p["min_nodes"],
                "max_nodes": p["max_nodes"],
                "subnet": subnet,
                "zones": [f"{region}-{z}" for z in ZONE_LETTERS[: d.ir.placement.zones]],
            },
        )
        gaps.append(
            f"`{node.id}` has a service account with the roles its connections need, but pods "
            "can use it only after you bind your Kubernetes service account to it with "
            "Workload Identity."
        )
        gaps.append(f"`{node.id}` has a private control plane. Reach it from inside the network.")


def static_sites(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    for node in d.of("static_site"):
        maps["static_sites"].add(node.id, {"index_document": d.props(node)["index_document"]})
        gaps.append(
            f"`{node.id}` is a private Cloud Storage bucket served through Cloud CDN. Anything "
            "you upload can be read by any visitor through the site's address, so put only site "
            "files in it, with your own pipeline. Check that private bucket access is generally "
            "available to your project before relying on it."
        )
