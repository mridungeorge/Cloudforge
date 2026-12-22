"""Render an Azure Terraform project from the IR.

Built so far: the kinds the three golden designs use. Other kinds are refused by name
rather than skipped, so a bundle never silently leaves part of the design out.
"""

from typing import Any

from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.sizes import (
    FLEX_MEMORY,
    POSTGRES_STORAGE_GB,
    REDIS,
    UBUNTU_MIN_DISK_GB,
    SizeError,
    container_app_cpu,
    cosmos_backup_tier,
    instance_size,
)
from cloudforge.generate.common import (
    GITIGNORE,
    PRECOMMIT,
    TERRAFORM_VERSION,
    Design,
    GenerationError,
    Map,
    allowed_regions,
    bootstrap_tags,
    ci_workflow,
    module_call,
    output,
    policy_data,
    region_variable,
    root_variables,
    slug,
    variable,
)
from cloudforge.generate.hcl import Expr, attributes, to_hcl
from cloudforge.ir.models import INTERNET, ArchitectureIR, Node

PROVIDERS = {
    "azurerm": ("hashicorp/azurerm", "~> 5.0"),
    "random": ("hashicorp/random", "~> 3.0"),
}
TFLINT_AZURERM = "0.33.0"
SUPPORTED = {
    "api_gateway",
    "backup_policy",
    "cache",
    "cdn",
    "dns_zone",
    "firewall_rules",
    "object_storage",
    "vm_group",
    "container_service",
    "load_balancer_http",
    "nat_egress",
    "network",
    "pubsub_topic",
    "sql_database",
    "subnet_tier",
    "waf",
    "function",
    "kms_key",
    "nosql_database",
    "observability",
    "queue",
    "secrets",
    "workload_identity",
    "vm_single",
    "kubernetes",
    "static_site",
}
RUNTIMES = {"python": ("python", "3.12"), "nodejs": ("node", "22")}
COSMOS_MAX_BACKUP_DAYS = 30
MAX_LOCK_SECONDS = 300
MOCK_SSH_KEY = (
    "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQCfkOAKKCBW7uQ/fAbLhr34"
    "BjSyMagOhBaaZmORmWZ9HMdnZNSSvxU1DWDhS7IJI9x0mlSEd87bHKtfWQCVlQ01WW5AOYWK2WI19zzY"
    "FjkGifBo375sbJSWvP52NbFhkiDMqRjF30S6sCinGGYATXkEohMuhs/OZAG/oKJ7/MQ4ie0RggfoByPy"
    "SCs3Cg1HZaoGyo65CocX77a6OYhOFhbIkOD56j4h9Re2oXDxk4zyLs31SBtPITeVS5C4AnTvgv4hEH5I"
    "MZYHu6QFxqnGEvo/5DlB5IWjGNN1+RzGiPVfA0hoS1zyRZvsCCxWUrpmYxi6f8DcH1Qz2L6dujpnDzjD"
    " mock-only"
)  # a public key whose private half was discarded; used by mocked tests only
GATEWAY = "gateway.identity"  # node ids cannot contain a dot, so this never collides
MODULE_PROVIDERS = {"security": ["azurerm", "random"], "data": ["azurerm", "random"]}
SQL_MAX_BACKUP_DAYS = 35
SQL_NAMESPACE = {
    "mysql": "Microsoft.DBforMySQL/flexibleServers",
    "postgresql": "Microsoft.DBforPostgreSQL/flexibleServers",
}
SUBNET_KINDS = (
    "load_balancer_http",
    "vm_group",
    "container_service",
    "sql_database",
    "cache",
    "vm_single",
    "kubernetes",
)
MAP_NAMES = {
    "security": ["secrets", "kms_keys", "workload_roles"],
    "network": ["subnets", "flows", "public_ingress", "cdn_ingress", "gateway_subnets"],
    "data": [
        "tables",
        "table_access",
        "queues",
        "topics",
        "subscriptions",
        "sql_databases",
        "buckets",
        "caches",
        "cache_access",
    ],
    "compute": ["functions", "container_services", "vm_groups", "vms", "clusters"],
    "edge": [
        "apis",
        "api_functions",
        "wafs",
        "load_balancers",
        "cdns",
        "cdn_wafs",
        "dns_zones",
        "dns_records",
        "static_sites",
    ],
}


def _env_name(node_id: str) -> str:
    return node_id.upper().replace("-", "_")


def _delegation(d: Design, node: Node) -> str | None:
    if node.kind == "container_service":
        return "Microsoft.App/environments"
    if node.kind == "sql_database":
        return SQL_NAMESPACE[d.props(node)["engine"]]
    return None


def _subnet(node_id: str) -> Expr:
    return Expr(f'module.network.subnet_ids["{node_id}"]')


def _network(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    networks = d.of("network")
    if len(networks) > 1:
        raise GenerationError("only one network per design is supported")
    placed = d.of(*SUBNET_KINDS)
    if not networks:
        if placed:
            raise GenerationError(f"{placed[0].id}: needs a network and a subnet tier")
        return
    if len(placed) > 255:
        raise GenerationError("too many placed workloads for one network")
    for index, node in enumerate(placed):
        if node.parent is None or node.parent not in d.nodes:
            raise GenerationError(f"{node.id}: place it in a subnet tier")
        maps["subnets"].add(
            node.id,
            {
                "tier": d.props(d.nodes[node.parent])["tier"],
                "index": index,
                "delegation": _delegation(d, node),
            },
        )
        if node.kind == "load_balancer_http":
            maps["gateway_subnets"].add(node.id, node.id)
    priority = 100
    for edge in d.ir.edges:
        if edge.from_ in maps["subnets"].values and edge.to in maps["subnets"].values:
            # Container Apps ingress listens on 443 and forwards to the container's own port.
            port = 443 if d.nodes[edge.to].kind == "container_service" else edge.port
            maps["flows"].add(
                f"{edge.from_}.{edge.to}",
                {
                    "from": edge.from_,
                    "to": edge.to,
                    "port": port,
                    "protocol": "Udp" if edge.protocol == "udp" else "Tcp",
                    "priority": priority,
                },
                f"ir edge: {edge.from_} -> {edge.to}",
            )
            priority += 10
    priority = 300
    for node in d.of("load_balancer_http"):
        direct = [e for e, _ in d.into(node.id, INTERNET, "waf")]
        if direct:
            for port in sorted({e.port for e in direct} | {80, 443}):
                maps["public_ingress"].add(
                    f"{node.id}.{port}",
                    {"to": node.id, "port": port, "priority": priority},
                    f"ir node: {node.id}",
                )
                priority += 10
        elif d.into(node.id, "cdn"):
            maps["cdn_ingress"].add(node.id, {"to": node.id, "priority": priority})
            priority += 10
        else:
            raise GenerationError(f"{node.id}: only public load balancers are built for Azure")
    for nat in d.of("nat_egress"):
        if d.props(nat)["per_zone"]:
            gaps.append(
                f"`{nat.id}` asks for NAT per zone. One NAT gateway is created, so outbound "
                "access does not survive the loss of its zone."
            )


ENDPOINTS = "private-endpoints"  # the subnet that holds private endpoints; not a node id
_NOT_CLIENTS = ("backup_policy", "observability")


def _private_stores(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    """Close the public endpoint of each Cosmos DB account and storage account that only
    workloads inside the network reach, and serve it through a private endpoint instead.

    Functions and the CDN run outside the network, so a store they reach keeps its public
    endpoint with Entra ID access only, and the gap is stated."""
    stores = [("tables", k, "Cosmos DB") for k in maps["tables"].values]
    stores += [("buckets", k, "storage") for k in maps["buckets"].values]
    if not stores:
        return
    placed = maps["subnets"].values
    private = False
    for map_name, key, service in stores:
        clients = [
            (source.id if source else e.from_)
            for e, source in d.into(key)
            if not (source and source.kind in _NOT_CLIENTS)
        ]
        outside = [c for c in clients if c not in placed]
        inside = bool(placed) and not outside
        maps[map_name].values[key]["private"] = inside
        private = private or inside
        if not placed:
            gaps.append(
                f"`{key}` ({service}) keeps its public endpoint: the design has no network. "
                "Entra ID roles are the only way in; shared keys and local accounts are off."
            )
        elif outside:
            gaps.append(
                f"`{key}` ({service}) keeps its public endpoint because "
                f"{', '.join(f'`{c}`' for c in outside)} runs outside the network. Entra ID "
                "roles are the only way in; shared keys and local accounts are off."
            )
    if private:
        maps["subnets"].add(
            ENDPOINTS,
            {"tier": "data", "index": len(placed), "delegation": None},
            "private endpoints for the stores reached only from inside the network",
        )


def _databases(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    for node in d.of("sql_database"):
        p = d.props(node)
        engine = p["engine"]
        try:
            sku = instance_size(
                d.catalog.root, node, f"database_{engine}", p["vcpu"], p["memory_gb"], "azure"
            )
        except SizeError as error:
            raise GenerationError(str(error)) from error
        storage = p["storage_gb"]
        if engine == "postgresql":
            storage = next((s for s in POSTGRES_STORAGE_GB if s >= storage), None)
            if storage is None:
                raise GenerationError(f"{node.id}: PostgreSQL storage stops at 16 TB")
        elif storage > 16384:
            raise GenerationError(f"{node.id}: MySQL storage stops at 16 TB")
        days = p["backup_retention_days"]
        for policy, _ in [(s, e) for e, s in d.into(node.id, "backup_policy")]:
            assert policy is not None
            asked = d.props(policy)["retention_days"]
            days = max(days, min(asked, SQL_MAX_BACKUP_DAYS))
            if asked > SQL_MAX_BACKUP_DAYS:
                gaps.append(
                    f"`{policy.id}` asks to keep `{node.id}` backups for {asked} days. The "
                    f"server keeps at most {SQL_MAX_BACKUP_DAYS} days."
                )
        maps["sql_databases"].add(
            node.id,
            {
                "engine": engine,
                "sku_name": sku,
                "storage_gb": storage,
                "multi_zone": p["multi_zone"] and d.ir.placement.zones > 1,
                "backup_retention_days": days,
                "subnet_id": _subnet(node.id),
            },
        )
    for node in d.of("pubsub_topic"):
        maps["topics"].add(node.id, {})
        for _, target in d.out(node.id):
            if target.kind != "queue":
                raise GenerationError(
                    f"{node.id} -> {target.id}: put a queue between a topic and its consumer"
                )
            maps["subscriptions"].add(
                f"{node.id}.{target.id}",
                {"topic": node.id, "queue": target.id},
                f"ir edge: {node.id} -> {target.id}",
            )


def _containers(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    for node in d.of("container_service"):
        p = d.props(node)
        cpu = container_app_cpu(p["vcpu"], p["memory_gb"])
        if cpu > 4:
            raise GenerationError(f"{node.id}: a consumption app has at most 4 vCPU and 8 GiB")
        inbound = d.into(node.id, "load_balancer_http")
        port = inbound[0][0].port if inbound else p["container_port"]
        if inbound and inbound[0][0].protocol == "https":
            gaps.append(
                f"Traffic to `{node.id}` is HTTPS as far as the environment's ingress. The "
                f"ingress calls the container on port {port} over HTTP inside the environment."
            )
        maps["container_services"].add(
            node.id,
            {
                "cpu": cpu,
                "memory": f"{cpu * 2:g}Gi",
                "min_instances": p["min_instances"],
                "max_instances": p["max_instances"],
                "port": port,
                "image": Expr(f'var.images["{node.id}"]'),
                "subnet_id": _subnet(node.id),
                "identity_id": Expr(f'module.security.identity_ids["{node.id}"]'),
                "client_id": Expr(f'module.security.client_ids["{node.id}"]'),
                "settings": _settings(d, node),
            },
        )


def _gateway_identity(node_id: str) -> str:
    return f"{node_id}.gateway"  # node ids cannot contain a dot


def _load_balancers(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    protected: dict[str, str] = {}
    for node in d.of("waf"):
        targets = d.out(node.id)
        if not targets:
            raise GenerationError(f"{node.id}: connect the WAF to what it protects")
        rate = d.props(node)["rate_limit_per_5_min"]
        for _, target in targets:
            if target.kind == "load_balancer_http":
                protected[target.id] = node.id
                maps["wafs"].add(node.id, {"rate_limit": rate})
            elif target.kind == "cdn":
                maps["cdn_wafs"].add(node.id, {"cdn": target.id, "rate_limit": rate})
            else:
                raise GenerationError(
                    f"{node.id} -> {target.id}: a WAF here protects a CDN or a load balancer"
                )
    for node in d.of("load_balancer_http"):
        targets = d.out(node.id)
        if len(targets) != 1 or targets[0][1].kind not in ("container_service", "vm_group"):
            raise GenerationError(
                f"{node.id}: connect it to one container service or VM group; "
                "other backends are not built for Azure yet"
            )
        edge, target = targets[0]
        container = target.kind == "container_service"
        behind_cdn = next((s.id for _, s in d.into(node.id, "cdn") if s), None)
        if behind_cdn and node.id not in maps["cdn_ingress"].values:
            raise GenerationError(f"{node.id}: reach it either through the CDN or directly")
        if not container and edge.protocol == "https":
            gaps.append(
                f"`{node.id}` calls `{target.id}` over HTTPS. Each virtual machine must serve a "
                f"publicly trusted certificate for your domain on port {edge.port}."
            )
        maps["load_balancers"].add(
            node.id,
            {
                "subnet_id": _subnet(node.id),
                "identity_id": Expr(
                    f'module.security.identity_ids["{_gateway_identity(node.id)}"]'
                ),
                "backend_fqdn": (
                    Expr(f'module.compute.container_fqdns["{target.id}"]') if container else None
                ),
                "backend_protocol": "Https" if container or edge.protocol == "https" else "Http",
                "backend_port": 443 if container else edge.port,
                "health_check_path": d.props(node)["health_check_path"],
                "waf": protected.get(node.id),
                "cdn": behind_cdn,
            },
        )
    for node in d.of("cdn"):
        origins = d.out(node.id)
        if len(origins) != 1 or origins[0][1].kind != "load_balancer_http":
            raise GenerationError(
                f"{node.id}: a CDN needs one load balancer origin; "
                "other origins are not built for Azure yet"
            )
        maps["cdns"].add(node.id, {"origin": origins[0][1].id})
        if d.props(node)["cache_seconds"]:
            gaps.append(
                f"`{node.id}` follows the cache headers your application sends. The design's "
                f"{d.props(node)['cache_seconds']} second cache time is not forced."
            )
    if len(maps["cdns"].values) > 1:
        raise GenerationError("one CDN per design is supported on Azure")
    for node in d.of("dns_zone"):
        maps["dns_zones"].add(node.id, {"domain": d.props(node)["domain"]})
        pointed = [t for _, t in d.out(node.id)]
        for target in pointed[:1]:
            while target.kind == "waf":
                target = d.out(target.id)[0][1]
            if target.kind != "cdn":
                raise GenerationError(f"{node.id} -> {target.id}: point DNS at a CDN on Azure")
            maps["dns_records"].add(node.id, {"zone": node.id, "cdn": target.id})


def _machines(d: Design, maps: dict[str, Map], zones: int) -> None:
    for node in d.of("vm_group"):
        p = d.props(node)
        try:
            sku = instance_size(d.catalog.root, node, "compute", p["vcpu"], p["memory_gb"], "azure")
        except SizeError as error:
            raise GenerationError(str(error)) from error
        if p["os_disk_gb"] < UBUNTU_MIN_DISK_GB:
            raise GenerationError(
                f"{node.id}: the Ubuntu image needs a disk of {UBUNTU_MIN_DISK_GB} GB or more"
            )
        maps["vm_groups"].add(
            node.id,
            {
                "sku": sku,
                "min_instances": p["min_instances"],
                "max_instances": p["max_instances"],
                "os_disk_gb": p["os_disk_gb"],
                "subnet_id": _subnet(node.id),
                "identity_id": Expr(f'module.security.identity_ids["{node.id}"]'),
                "backend_pool_ids": [
                    Expr(f'module.edge.backend_pool_ids["{source.id}"]')
                    for _, source in d.into(node.id, "load_balancer_http")
                    if source
                ],
            },
        )


def _image_disk(d: Design, node: Node) -> tuple[str, int]:
    """The VM size and OS disk for a single machine."""
    p = d.props(node)
    try:
        sku = instance_size(d.catalog.root, node, "compute", p["vcpu"], p["memory_gb"], "azure")
    except SizeError as error:
        raise GenerationError(str(error)) from error
    if p["os_disk_gb"] < UBUNTU_MIN_DISK_GB:
        raise GenerationError(
            f"{node.id}: the Ubuntu image needs a disk of {UBUNTU_MIN_DISK_GB} GB or more"
        )
    return sku, p["os_disk_gb"]


def _single_machines(d: Design, maps: dict[str, Map]) -> None:
    for node in d.of("vm_single"):
        sku, disk = _image_disk(d, node)
        maps["vms"].add(
            node.id,
            {
                "sku": sku,
                "os_disk_gb": disk,
                "subnet_id": _subnet(node.id),
                "identity_id": Expr(f'module.security.identity_ids["{node.id}"]'),
            },
        )


def _clusters(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    for node in d.of("kubernetes"):
        p = d.props(node)
        tier = d.props(d.nodes[node.parent])["tier"] if node.parent in d.nodes else None
        if tier != "private" or not d.of("nat_egress"):
            raise GenerationError(
                f"{node.id}: a cluster needs a private subnet tier and NAT egress to pull images"
            )
        try:
            sku = instance_size(
                d.catalog.root, node, "compute", p["node_vcpu"], p["node_memory_gb"], "azure"
            )
        except SizeError as error:
            raise GenerationError(str(error)) from error
        if p["min_nodes"] > p["max_nodes"]:
            raise GenerationError(f"{node.id}: min_nodes is above max_nodes")
        maps["clusters"].add(
            node.id,
            {
                "version": p["version"],
                "node_sku": sku,
                "min_nodes": p["min_nodes"],
                "max_nodes": p["max_nodes"],
                "subnet_id": _subnet(node.id),
            },
        )
        gaps.append(
            f"`{node.id}` has a workload identity with the roles its connections need, but pods "
            "can use it only after you add a federated credential for your service account."
        )


def _static_sites(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    for node in d.of("static_site"):
        maps["static_sites"].add(node.id, {})
        gaps.append(
            f"`{node.id}` is a Static Web App. The service has no Australian region, so its "
            "management location is outside Australia (`static_site_location`) and content is "
            "served from Azure's global network. Publish the files with your own pipeline."
        )
        index = d.props(node)["index_document"]
        if index != "index.html":
            gaps.append(
                f"`{node.id}` asks for `{index}`. Static Web Apps serves index.html; add a "
                "route rule in staticwebapp.config.json."
            )


def _stores(d: Design, maps: dict[str, Map], zones: int) -> None:
    for node in d.of("object_storage"):
        p = d.props(node)
        if d.out(node.id):
            raise GenerationError(f"{node.id}: storage events are not built for Azure yet")
        maps["buckets"].add(
            node.id,
            {"versioning": p["versioning"], "noncurrent_expiry_days": p["noncurrent_expiry_days"]},
        )
    for node in d.of("cache"):
        p = d.props(node)
        sku = next((name for name, gb in REDIS if gb >= p["memory_gb"]), None)
        if sku is None:
            raise GenerationError(f"{node.id}: no balanced Redis size holds {p['memory_gb']} GB")
        maps["caches"].add(
            node.id,
            {
                "sku_name": f"Balanced_{sku}",
                "multi_zone": p["multi_zone"] and zones > 1,
                "subnet_id": _subnet(node.id),
            },
        )


def _data(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    for policy in d.of("backup_policy"):
        for _, target in d.out(policy.id):
            if target.kind not in ("sql_database", "nosql_database"):
                raise GenerationError(
                    f"{policy.id} -> {target.id}: backing up {target.kind} is not built "
                    "for Azure yet"
                )
    backups = {
        target.id: (policy, d.props(policy)["retention_days"])
        for policy in d.of("backup_policy")
        for _, target in d.out(policy.id)
    }
    for node in d.of("nosql_database"):
        p = d.props(node)
        days = None
        if node.id in backups:
            policy, days = backups[node.id]
            if days > COSMOS_MAX_BACKUP_DAYS:
                gaps.append(
                    f"`{policy.id}` asks to keep `{node.id}` backups for {days} days. Cosmos DB "
                    f"continuous backup keeps at most {COSMOS_MAX_BACKUP_DAYS} days. Add an export "
                    "job if you need the rest."
                )
        tier = cosmos_backup_tier(days, p["point_in_time_recovery"])
        maps["tables"].add(
            node.id, {"partition_key": p["partition_key"], "continuous_backup_tier": tier}
        )
    for node in d.of("queue"):
        p = d.props(node)
        lock = p["visibility_timeout_seconds"]
        if not 5 <= lock <= MAX_LOCK_SECONDS:
            raise GenerationError(
                f"{node.id}: a Service Bus lock lasts 5 to {MAX_LOCK_SECONDS} seconds, not {lock}"
            )
        maps["queues"].add(
            node.id, {"lock_seconds": lock, "max_receive_count": p["max_receive_count"]}
        )


def _grant(role: str, scope: str | None = None, secret: str | None = None) -> dict[str, Any]:
    return {"role": role, "scope": Expr(scope) if scope else None, "secret": secret}


def _identities(d: Design, maps: dict[str, Map]) -> None:
    for node in d.of("kms_key"):
        maps["kms_keys"].add(
            node.id, {"deletion_window_days": d.props(node)["deletion_window_days"]}
        )
    for node in d.of("secrets"):
        maps["secrets"].add(
            node.id, {"recovery_window_days": d.props(node)["recovery_window_days"]}
        )
    for node in d.of(
        "function", "container_service", "vm_group", "vm_single", "kubernetes", "workload_identity"
    ):
        assignments: dict[str, Any] = {}

        for _, target in d.out(node.id):
            t = target.id
            match target.kind:
                case "queue":
                    assignments[f"send.{t}"] = _grant(
                        "Azure Service Bus Data Sender", f'module.data.queue_ids["{t}"]'
                    )
                case "object_storage":
                    assignments[f"objects.{t}"] = _grant(
                        "Storage Blob Data Contributor", f'module.data.bucket_ids["{t}"]'
                    )
                case "cache":
                    maps["cache_access"].add(
                        f"{node.id}.{t}",
                        {
                            "cache": t,
                            "principal_id": Expr(f'module.security.principal_ids["{node.id}"]'),
                        },
                        f"ir edge: {node.id} -> {t}",
                    )
                case "pubsub_topic":
                    assignments[f"send.{t}"] = _grant(
                        "Azure Service Bus Data Sender", f'module.data.topic_ids["{t}"]'
                    )
                case "sql_database":
                    assignments[f"password.{t}"] = _grant(
                        "Key Vault Secrets User", f'module.data.sql_vault_ids["{t}"]'
                    )
                case "secrets":
                    assignments[f"read.{t}"] = _grant("Key Vault Secrets User", secret=t)
                case "nosql_database":
                    maps["table_access"].add(
                        f"{node.id}.{t}",
                        {
                            "table": t,
                            "principal_id": Expr(f'module.security.principal_ids["{node.id}"]'),
                        },
                        f"ir edge: {node.id} -> {t}",
                    )
        for _, source in d.into(node.id, "queue"):
            assert source is not None
            assignments[f"receive.{source.id}"] = _grant(
                "Azure Service Bus Data Receiver", f'module.data.queue_ids["{source.id}"]'
            )
        maps["workload_roles"].add(
            node.id, {"assignments": assignments}, f"ir node: {node.id} (identity)"
        )
    for node in d.of("load_balancer_http"):
        maps["workload_roles"].add(
            _gateway_identity(node.id),
            {"assignments": {}},
            f"identity {node.id} reads its TLS certificate with",
        )
    if d.of("api_gateway"):
        maps["workload_roles"].add(
            GATEWAY, {"assignments": {}}, "identity API Management uses to call functions"
        )


def _settings(d: Design, node: Node) -> dict[str, Any]:
    """What the code needs to find the things its edges point at. Names only, never keys."""
    settings: dict[str, Any] = {"CLOUDFORGE_NODE": node.id}
    for _, target in d.out(node.id):
        t = target.id
        match target.kind:
            case "queue":
                settings["SERVICEBUS_NAMESPACE"] = Expr("module.data.namespace_fqdn")
                settings[f"QUEUE_{_env_name(t)}"] = t
            case "nosql_database":
                settings[f"COSMOS_ENDPOINT_{_env_name(t)}"] = Expr(
                    f'module.data.table_endpoints["{t}"]'
                )
            case "object_storage":
                settings[f"BLOB_ENDPOINT_{_env_name(t)}"] = Expr(
                    f'module.data.bucket_endpoints["{t}"]'
                )
            case "cache":
                settings[f"REDIS_HOST_{_env_name(t)}"] = Expr(f'module.data.cache_hostnames["{t}"]')
            case "pubsub_topic":
                settings["SERVICEBUS_NAMESPACE"] = Expr("module.data.namespace_fqdn")
                settings[f"TOPIC_{_env_name(t)}"] = t
            case "sql_database":
                settings[f"SQL_HOST_{_env_name(t)}"] = Expr(f'module.data.sql_fqdns["{t}"]')
                settings[f"KEY_VAULT_URI_{_env_name(t)}"] = Expr(
                    f'module.data.sql_vault_uris["{t}"]'
                )
            case "secrets":
                settings[f"KEY_VAULT_URI_{_env_name(t)}"] = Expr(
                    f'module.security.secret_vault_uris["{t}"]'
                )
    for _, source in d.into(node.id, "queue"):
        assert source is not None
        settings["ServiceBusConnection__fullyQualifiedNamespace"] = Expr(
            "module.data.namespace_fqdn"
        )
        settings["ServiceBusConnection__credential"] = "managedidentity"
        settings["ServiceBusConnection__clientId"] = Expr(
            f'module.security.client_ids["{node.id}"]'
        )
        settings["QUEUE_NAME"] = source.id
    return settings


def _compute(d: Design, maps: dict[str, Map]) -> None:
    for node in d.of("function"):
        p = d.props(node)
        memory = next((m for m in FLEX_MEMORY if m >= p["memory_mb"]), None)
        if memory is None:
            raise GenerationError(
                f"{node.id}: Flex Consumption offers at most {FLEX_MEMORY[-1]} MB"
            )
        runtime, version = RUNTIMES[p["runtime"]]
        minutes, seconds = divmod(p["timeout_seconds"], 60)
        maps["functions"].add(
            node.id,
            {
                "runtime_name": runtime,
                "runtime_version": version,
                "memory_mb": memory,
                "timeout": f"00:{minutes:02d}:{seconds:02d}",
                "identity_id": Expr(f'module.security.identity_ids["{node.id}"]'),
                "client_id": Expr(f'module.security.client_ids["{node.id}"]'),
                "principal_id": Expr(f'module.security.principal_ids["{node.id}"]'),
                "behind_gateway": bool(d.into(node.id, "api_gateway")),
                "settings": _settings(d, node),
            },
        )


def _edge(d: Design, maps: dict[str, Map], gaps: list[str]) -> None:
    for node in d.of("api_gateway"):
        p = d.props(node)
        maps["apis"].add(
            node.id, {"require_auth": p["require_auth"], "throttle_rps": p["throttle_rps"]}
        )
        if p["require_auth"]:
            gaps.append(
                f"`{node.id}` limits each subscription to {p['throttle_rps'] * 60} calls a minute. "
                "The consumption tier has no separate burst limit."
            )
        else:
            gaps.append(
                f"`{node.id}` does not require a subscription, so no rate limit is applied."
            )
        for index, (_, target) in enumerate(d.out(node.id)):
            if target.kind != "function":
                raise GenerationError(
                    f"{node.id} -> {target.id}: only function backends are built for Azure"
                )
            maps["api_functions"].add(
                f"{node.id}.{target.id}",
                {
                    "api": node.id,
                    "function": target.id,
                    "path": "" if index == 0 else target.id,
                    "hostname": Expr(f'module.compute.function_hostnames["{target.id}"]'),
                },
                f"ir edge: {node.id} -> {target.id}",
            )


def _required_providers(names: list[str]) -> str:
    blocks = []
    for name in names:
        source, version = PROVIDERS[name]
        pairs = [("source", to_hcl(source)), ("version", to_hcl(version))]
        blocks.append(f"    {name} = {{\n{attributes(pairs, 3)}\n    }}")
    return (
        f'terraform {{\n  required_version = "{TERRAFORM_VERSION}"\n\n'
        "  required_providers {\n" + "\n".join(blocks) + "\n  }\n}\n"
    )


PROVIDER_BLOCK = """provider "azurerm" {
  features {}

  subscription_id     = var.subscription_id
  storage_use_azuread = true
}
"""


def generate(ir: ArchitectureIR, catalog: Catalog) -> dict[str, str]:
    """Return every file of the project, keyed by path. Deterministic for a given input."""
    d = Design(ir, catalog)
    ir = d.ir  # without the provider services, which NOT_INCLUDED.md lists
    missing = [f"{n.id} ({n.kind})" for n in ir.nodes if n.kind not in SUPPORTED]
    if missing:
        raise GenerationError(f"not built for Azure yet: {', '.join(missing)}")

    maps = {name: Map() for names in MAP_NAMES.values() for name in names}
    gaps: list[str] = []
    _network(d, maps, gaps)
    _data(d, maps, gaps)
    _databases(d, maps, gaps)
    _identities(d, maps)
    _compute(d, maps)
    _containers(d, maps, gaps)
    _stores(d, maps, ir.placement.zones)
    _private_stores(d, maps, gaps)
    _machines(d, maps, ir.placement.zones)
    _single_machines(d, maps)
    _clusters(d, maps, gaps)
    _static_sites(d, maps, gaps)
    _load_balancers(d, maps, gaps)
    _edge(d, maps, gaps)

    network = next(iter(d.of("network")), None)
    has_data = any(maps[m].values for m in MAP_NAMES["data"])
    has_functions = bool(maps["functions"].values)
    containers = list(maps["container_services"].values)
    machines = list(maps["vm_groups"].values)
    vms = list(maps["vms"].values)
    clusters = list(maps["clusters"].values)
    sites = list(maps["static_sites"].values)
    has_compute = has_functions or bool(containers or machines or vms or clusters)
    has_apis = bool(maps["apis"].values)
    balancers = list(maps["load_balancers"].values)
    cdns = list(maps["cdns"].values)
    has_edge = has_apis or bool(balancers or sites or maps["dns_zones"].values)
    needs_domain = bool(cdns) or any(
        v["backend_fqdn"] is None for v in maps["load_balancers"].values.values()
    )
    zone_list: Any = [str(z) for z in range(1, ir.placement.zones + 1)]
    present = {
        "security": True,
        "network": network is not None,
        "data": has_data,
        "compute": has_compute,
        "edge": has_edge,
    }
    used = [m for m, here in present.items() if here] + ["observability"]

    environment = ir.project.environment
    name = slug(f"{ir.project.name}-{environment}")[:20].rstrip("-")
    location = catalog.regions[ir.placement.primary_region].azure
    zone_redundant = ir.placement.zones > 1
    observability = next(iter(d.of("observability")), None)
    obs = d.props(observability) if observability else None
    retention = obs["log_retention_days"] if obs else 365
    budget = ir.requirements.budget_monthly_usd

    allowed = allowed_regions(ir, catalog, "azure")
    variables = root_variables(
        name,
        environment,
        "location",
        "Azure region for the deployment.",
        location,
        allowed,
        ir.project.owner,
        "tag",
    )
    tfvars = [f"name     = {to_hcl(name)}", f"location = {to_hcl(location)}"]
    mock_vars: dict[str, Any] = {}

    def require(var: str, description: str, example: str, mock: str) -> None:
        variables.append(variable(var, "string", description))
        tfvars.append(f"{var} = {to_hcl(example)}")
        mock_vars[var] = mock

    zero = "00000000-0000-0000-0000-000000000000"
    require("subscription_id", "Subscription to deploy into.", "SUBSCRIPTION_ID", zero)
    if containers:
        variables.append(variable("images", "map(string)", "Container image per service."))
        examples = {s: "REGISTRY.azurecr.io/app:TAG" for s in containers}
        tfvars.append(f"images = {to_hcl(examples)}")
        quickstart = "mcr.microsoft.com/k8se/quickstart:latest"
        mock_vars["images"] = {s: quickstart for s in containers}
    if balancers:
        require(
            "certificate_secret_id",
            "Key Vault secret id of the TLS certificate the load balancer serves.",
            "https://VAULT.vault.azure.net/secrets/NAME",
            "https://example.vault.azure.net/secrets/tls",
        )
    if needs_domain:
        require("domain_name", "Host name users visit.", "www.example.com", "www.example.com")
    if sites:
        variables.append(
            variable(
                "static_site_location",
                "string",
                "Region that manages the Static Web App; it has no Australian region.",
                "eastasia",
            )
        )
    if machines or vms or clusters:
        require(
            "admin_ssh_public_key",
            "SSH public key for virtual machine administrators.",
            "ssh-rsa AAAA... you@example.com",
            MOCK_SSH_KEY,
        )
    if has_apis:
        require(
            "backend_client_id",
            "Client id of an Entra app registration that stands for the backend functions.",
            "APP_REGISTRATION_CLIENT_ID",
            "11111111-1111-1111-1111-111111111111",
        )
    if obs is None:
        require("alert_email", "Address for alerts.", "ops@example.com", "a@b.co")
    if budget:
        require(
            "budget_start_date",
            "First day of the current month, as YYYY-MM-01T00:00:00Z.",
            "YYYY-MM-01T00:00:00Z",
            "2027-01-01T00:00:00Z",
        )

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
    if network:
        locals_text.append(f"\n  # ir node: {network.id}")
        locals_text.append(f"  vnet_cidr = {to_hcl(d.props(network)['cidr'])}")
        nat = next(iter(d.of("nat_egress")), None)
        if nat:
            locals_text.append(f"\n  # ir node: {nat.id}")
        locals_text.append(f"  nat = {to_hcl(nat is not None)}")
        for node in d.of("firewall_rules"):
            locals_text.append(f"\n  # ir node: {node.id}")
            locals_text.append("  # Its rules are flows and public_ingress above, from the edges.")
        for node in d.of("subnet_tier"):
            locals_text.append(f"\n  # ir node: {node.id}")
            locals_text.append("  # Its tier is set on the subnets of the workloads placed in it.")
    # Nodes that shape settings rather than create their own map entry.
    for node in d.of("backup_policy", "observability"):
        locals_text.append(f"\n  # ir node: {node.id}")
        if node.kind == "observability":
            assert obs is not None
            locals_text.append(f"  alert_email = {to_hcl(obs['alert_email'])}")
        else:
            targets = [t.id for _, t in d.out(node.id)]
            locals_text.append(f"  # Sets the backup settings of: {', '.join(targets) or 'none'}")
    locals_text.append("}\n")

    def local(*names: str) -> dict[str, Any]:
        return {n: Expr(f"local.{n}") for n in names}

    email = Expr("local.alert_email" if obs else "var.alert_email")
    base = {
        "name": Expr("var.name"),
        "location": Expr("module.security.location"),
        "resource_group_name": Expr("module.security.resource_group_name"),
        "suffix": Expr("module.security.suffix"),
        "tags": Expr("local.tags"),
    }
    calls = [
        module_call(
            "security",
            {
                "name": Expr("var.name"),
                "location": Expr("var.location"),
                "tags": Expr("local.tags"),
                "log_retention_days": retention,
            }
            | local(*MAP_NAMES["security"]),
        )
    ]
    if network:
        calls.append(
            module_call(
                "network",
                {k: v for k, v in base.items() if k != "suffix"}
                | local("vnet_cidr", "nat", *MAP_NAMES["network"]),
            )
        )
    if has_data:
        data_args = base | {
            "zone_redundant": zone_redundant,
            "tenant_id": Expr("module.security.tenant_id"),
            "deployer_object_id": Expr("module.security.object_id"),
        }
        if network:
            data_args["vnet_id"] = Expr("module.network.vnet_id")
        if ENDPOINTS in maps["subnets"].values:
            data_args["endpoint_subnet_id"] = Expr(f'module.network.subnet_ids["{ENDPOINTS}"]')
        calls.append(module_call("data", data_args | local(*MAP_NAMES["data"])))
    if has_compute:
        arguments = base | {
            "zone_redundant": zone_redundant,
            "workspace_id": Expr("module.security.workspace_id"),
            "tenant_id": Expr("module.security.tenant_id"),
        }
        if containers:
            arguments["vnet_id"] = Expr("module.network.vnet_id")
        if machines or vms or clusters:
            arguments["zones"] = zone_list
            arguments["admin_ssh_public_key"] = Expr("var.admin_ssh_public_key")
        if has_apis:
            arguments["backend_client_id"] = Expr("var.backend_client_id")
            arguments["gateway_client_id"] = Expr(f'module.security.client_ids["{GATEWAY}"]')
        calls.append(module_call("compute", arguments | local(*MAP_NAMES["compute"])))
    if has_edge:
        edge_args = dict(base)
        if has_apis:
            edge_args |= {
                "publisher_email": email,
                "backend_client_id": Expr("var.backend_client_id"),
                "gateway_identity_id": Expr(f'module.security.identity_ids["{GATEWAY}"]'),
                "gateway_client_id": Expr(f'module.security.client_ids["{GATEWAY}"]'),
            }
        if balancers:
            edge_args["zones"] = zone_list
            edge_args["certificate_secret_id"] = Expr("var.certificate_secret_id")
        if needs_domain:
            edge_args["domain_name"] = Expr("var.domain_name")
        if sites:
            edge_args["static_site_location"] = Expr("var.static_site_location")
        calls.append(module_call("edge", edge_args | local(*MAP_NAMES["edge"])))

    sources: dict[str, Any] = {}
    for key in maps["secrets"].values:
        sources[f"vault.{key}"] = Expr(f'module.security.secret_vault_ids["{key}"]')
    for key in maps["tables"].values:
        sources[f"table.{key}"] = Expr(f'module.data.table_account_ids["{key}"]')
    for key in balancers:
        sources[f"gateway.{key}"] = Expr(f'module.edge.gateway_ids["{key}"]')
    for key in maps["sql_databases"].values:
        sources[f"sql.{key}"] = Expr(f'module.data.sql_server_ids["{key}"]')
    for key in maps["buckets"].values:
        sources[f"objects.{key}"] = Expr(
            f'"${{module.data.bucket_ids["{key}"]}}/blobServices/default"'
        )
    has_bus = bool(maps["queues"].values or maps["topics"].values)
    if has_bus:
        sources["servicebus"] = Expr("module.data.namespace_id")
    for key in maps["apis"].values:
        sources[f"api.{key}"] = Expr(f'module.edge.api_ids["{key}"]')
    observe: dict[str, Any] = {
        "name": Expr("var.name"),
        "resource_group_name": Expr("module.security.resource_group_name"),
        "resource_group_id": Expr("module.security.resource_group_id"),
        "subscription_id": Expr("var.subscription_id"),
        "tags": Expr("local.tags"),
        "workspace_id": Expr("module.security.workspace_id"),
        "alert_email": email,
        "log_sources": sources,
    }
    observe["location"] = Expr("module.security.location")
    observe["suffix"] = Expr("module.security.suffix")
    if has_functions:
        observe["insights_ids"] = Expr("module.compute.insights_ids")
    if has_bus:
        observe["servicebus_namespace_ids"] = {"bus": Expr("module.data.namespace_id")}
    if balancers:
        observe["gateway_ids"] = Expr("module.edge.gateway_ids")
    if maps["sql_databases"].values:
        observe["database_ids"] = {
            key: {
                "id": Expr(f'module.data.sql_server_ids["{key}"]'),
                "namespace": SQL_NAMESPACE[value["engine"]],
            }
            for key, value in maps["sql_databases"].values.items()
        }
    if machines:
        observe["scale_set_ids"] = Expr("module.compute.scale_set_ids")
    if vms:
        observe["vm_ids"] = Expr("module.compute.vm_ids")
    if network:
        observe["networks"] = {network.id: Expr("module.network.vnet_id")}
    if budget:
        observe["monthly_budget_usd"] = float(budget)
        observe["budget_start_date"] = Expr("var.budget_start_date")
    calls.append(module_call("observability", observe))

    outputs = [
        output("resource_group", "Everything is in this group.",
               "module.security.resource_group_name"),
    ]  # fmt: skip
    if balancers:
        outputs.append(
            output("public_addresses", "Point DNS here.", "module.edge.public_addresses")
        )
        grants = ", ".join(
            f'{key} = module.security.principal_ids["{_gateway_identity(key)}"]'
            for key in balancers
        )
        outputs.append(
            output(
                "certificate_readers",
                "Give these Key Vault Secrets User on the certificate vault.",
                f"{{ {grants} }}",
            )
        )
    if cdns:
        outputs.append(output("cdn_hostnames", "Front Door names.", "module.edge.cdn_hostnames"))
    if maps["dns_zones"].values:
        outputs.append(
            output("name_servers", "Delegate your domain to these.", "module.edge.name_servers")
        )
    if sites:
        outputs.append(
            output("static_site_hostnames", "Site addresses.", "module.edge.static_site_hostnames")
        )
    if clusters:
        outputs.append(output("cluster_names", "AKS clusters.", "module.compute.cluster_names"))
    if has_functions:
        outputs.append(
            output("function_names", "Publish code to these.", "module.compute.function_names")
        )
    if has_apis:
        outputs.append(output("api_endpoints", "API addresses.", "module.edge.api_endpoints"))

    env = f"infra/envs/{environment}"
    files = {
        f"{env}/main.tf": "\n".join(calls),
        f"{env}/locals.tf": "\n".join(locals_text),
        f"{env}/variables.tf": "\n".join(variables),
        f"{env}/outputs.tf": "\n".join(outputs),
        f"{env}/providers.tf": PROVIDER_BLOCK,
        f"{env}/versions.tf": _required_providers(["azurerm", "random"]),
        f"{env}/backend.tf": (
            "# Supply the account from the bootstrap output:\n"
            '#   terraform init -backend-config="resource_group_name=NAME" \\\n'
            '#     -backend-config="storage_account_name=NAME"\n'
            'terraform {\n  backend "azurerm" {\n'
            '    container_name   = "tfstate"\n'
            f"    key              = {to_hcl(f'{name}/terraform.tfstate')}\n"
            "    use_azuread_auth = true\n  }\n}\n"
        ),
        f"{env}/terraform.tfvars.example": "\n".join(tfvars) + "\n",
        f"{env}/tests/plan.tftest.hcl": _tests(maps, mock_vars),
    }

    templates = catalog.root / "templates" / "azure"
    for module in used:
        for path in sorted((templates / "modules" / module).glob("*.tf"), key=lambda p: p.parts):
            text = path.read_text("utf-8")
            if path.name == "main.tf":
                lifecycle = (
                    "lifecycle {\n    prevent_destroy = true\n  }" if environment == "prod" else ""
                )
                text = text.replace("# stateful", lifecycle).replace("\n  \n}", "\n}")
            files[f"infra/modules/{module}/{path.name}"] = text
        files[f"infra/modules/{module}/versions.tf"] = _required_providers(
            MODULE_PROVIDERS.get(module, ["azurerm"])
        )
        files[f"infra/modules/{module}/README.md"] = (
            f"# {module}\n\nInputs are described in `variables.tf`, outputs in `outputs.tf`.\n"
        )

    files["infra/bootstrap/main.tf"] = (templates / "bootstrap" / "main.tf").read_text("utf-8")
    files["infra/bootstrap/variables.tf"] = "\n".join(
        [
            variable("name", "string", "Prefix for the state resource group.", name),
            region_variable("location", "Region of the state account.", location, allowed),
            variable("subscription_id", "string", "Subscription that holds the state."),
        ]
    )
    files["infra/bootstrap/outputs.tf"] = "\n".join(
        [
            output("resource_group_name", "Pass to terraform init.",
                   "azurerm_resource_group.state.name"),
            output("storage_account_name", "Pass to terraform init.",
                   "azurerm_storage_account.state.name"),
        ]
    )  # fmt: skip
    files["infra/bootstrap/versions.tf"] = (
        _required_providers(["azurerm", "random"]) + "\n" + PROVIDER_BLOCK
    )
    files["infra/bootstrap/tags.tf"] = bootstrap_tags(
        ir.project.name, environment, ir.project.owner
    )
    files["infra/policy/data.json"] = policy_data(allowed, ir.requirements.data_residency)
    files.update(_support_files(name, location, environment, catalog.version, gaps))
    return dict(sorted(files.items()))


def _tests(maps: dict[str, Map], mock_vars: dict[str, Any]) -> str:
    """terraform test with mocked providers: checks counts against the IR."""
    client = {
        "tenant_id": "22222222-2222-2222-2222-222222222222",
        "subscription_id": "00000000-0000-0000-0000-000000000000",
        "object_id": "33333333-3333-3333-3333-333333333333",
        "client_id": "44444444-4444-4444-4444-444444444444",
    }
    mock = (
        'mock_provider "azurerm" {\n  mock_data "azurerm_client_config" {\n'
        f"    defaults = {to_hcl(client, 2)}\n  }}\n}}\n"
    )
    asserts = []
    for map_name, expression, label in (
        ("functions", "module.compute.function_names", "function apps"),
        ("tables", "module.data.table_account_ids", "tables"),
        ("queues", "module.data.queue_ids", "queues"),
        ("secrets", "module.security.secret_vault_ids", "secret vaults"),
        ("workload_roles", "module.security.identity_ids", "identities"),
        ("apis", "module.edge.api_endpoints", "APIs"),
        ("subnets", "module.network.subnet_ids", "subnets"),
        ("topics", "module.data.topic_ids", "topics"),
        ("sql_databases", "module.data.sql_server_ids", "databases"),
        ("container_services", "module.compute.container_fqdns", "container apps"),
        ("load_balancers", "module.edge.gateway_ids", "load balancers"),
        ("buckets", "module.data.bucket_ids", "object stores"),
        ("caches", "module.data.cache_ids", "caches"),
        ("vm_groups", "module.compute.scale_set_ids", "scale sets"),
        ("vms", "module.compute.vm_ids", "virtual machines"),
        ("clusters", "module.compute.cluster_names", "clusters"),
        ("static_sites", "module.edge.static_site_hostnames", "static sites"),
        ("cdns", "module.edge.cdn_hostnames", "CDN endpoints"),
    ):
        count = len(maps[map_name].values)
        if count:
            asserts.append((f"length({expression}) == {count}", f"expected {count} {label}"))

    run = 'run "plan_matches_design" {\n  command = plan\n'
    if mock_vars:
        values = attributes([(k, to_hcl(v, 2)) for k, v in mock_vars.items()], 2)
        run += f"\n  variables {{\n{values}\n  }}\n"
    for condition, message in asserts:
        run += (
            f"\n  assert {{\n    condition     = {condition}\n"
            f"    error_message = {to_hcl(message)}\n  }}\n"
        )
    return "\n".join([mock, 'mock_provider "random" {}\n', run + "}\n"])


def _support_files(
    name: str, location: str, environment: str, catalog_version: str, gaps: list[str]
) -> dict[str, str]:
    listed = "\n".join(f"- {gap}" for gap in gaps) or "- None recorded."
    readme = f"""# Infrastructure (Azure)

Generated by CloudForge from catalog {catalog_version}.
Region `{location}`, environment `{environment}`, name prefix `{name}`.

## Gaps compared with the design

{listed}

## Apply

1. `cd bootstrap && terraform init && terraform apply` creates the state account (once).
   Give yourself the Storage Blob Data Contributor role on it.
2. Create an Entra app registration for the backend and put its client id in tfvars, if asked.
3. `cd ../envs/{environment} && cp terraform.tfvars.example terraform.tfvars`, then fill it in.
4. `terraform init` with `-backend-config` for `resource_group_name` and `storage_account_name`.
5. `terraform plan -out tfplan`, review it, then `terraform apply tfplan`.

The account running this needs rights to create role assignments.

## Destroy

In `prod`, stateful resources have `prevent_destroy`. Remove it deliberately before
`terraform destroy`. Key vaults keep purge protection for their retention period.

## Assumptions

- Private endpoints are not created. Key Vault, Service Bus, Cosmos DB and storage are reachable
  on their public endpoints and protected by Entra ID roles. Local and shared keys are disabled.
- Virtual machines are plain Ubuntu 24.04. The Ansible project in `config/` hardens them and
  installs a placeholder web server. Encryption at host must be enabled for the subscription first:
  `az feature register --namespace Microsoft.Compute --name EncryptionAtHost`.
- Behind a CDN, the load balancer accepts only Front Door traffic carrying this profile's id.
- SQL servers are private to the network. Their passwords are generated at apply time and kept
  only in Key Vault.
- A load balancer needs your TLS certificate in Key Vault, and its identity (see the
  `certificate_readers` output) needs Key Vault Secrets User on that vault.
- Encryption at rest uses Microsoft-managed keys. A drawn encryption key is created but not
  attached to the services.
- Function apps are created empty; publish code from your delivery pipeline.
- Secret values are written outside Terraform.

## Cost and availability

The cost estimate and availability figure are shown in CloudForge with their sources. They are
estimates, not a quote or a guarantee, and are not repeated in this folder.
"""
    tflint = f"""plugin "terraform" {{
  enabled = true
  preset  = "recommended"
}}

plugin "azurerm" {{
  enabled = true
  version = "{TFLINT_AZURERM}"
  source  = "github.com/terraform-linters/tflint-ruleset-azurerm"
}}
"""
    return {
        "infra/README.md": readme,
        "infra/.tflint.hcl": tflint,
        "infra/.checkov.yaml": "framework:\n  - terraform\ncompact: true\nquiet: true\n",
        "infra/.pre-commit-config.yaml": PRECOMMIT,
        "infra/.gitignore": GITIGNORE,
        "infra/.github/workflows/terraform.yml": ci_workflow(environment, "azure", location),
    }
