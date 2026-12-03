"""Azure names a recipe may use. Mirrors the choices the Azure generator makes."""

from decimal import Decimal
from typing import Any

from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.sizes import (
    FLEX_MEMORY,
    POSTGRES_STORAGE_GB,
    PREMIUM_DISKS,
    REDIS,
    UBUNTU_MIN_DISK_GB,
    SizeError,
    container_app_cpu,
    cosmos_backup_tier,
    instance_size,
    size_entry,
)
from cloudforge.ir.models import ArchitectureIR, Node

ENGINES = {"postgresql": "PostgreSQL", "mysql": "MySQL"}
UNITS_PER_INSTANCE = 10


def _entry(node: Node, catalog: Catalog, ladder: str, vcpu: float, memory: float) -> dict[str, Any]:
    name = instance_size(catalog.root, node, ladder, vcpu, memory, "azure")
    entry = size_entry(catalog.root, ladder, name, "azure")
    if entry is None:
        raise SizeError(f"{node.id}: no price details for size {name}")
    return entry


def _first(node: Node, what: str, options: Any, wanted: float) -> Any:
    found = next((o for o in options if (o[1] if isinstance(o, tuple) else o) >= wanted), None)
    if found is None:
        raise SizeError(f"{node.id}: no {what} holds {wanted}")
    return found


def add_azure_names(
    names: dict[str, Any],
    node: Node,
    ir: ArchitectureIR,
    catalog: Catalog,
    props: dict[str, Any],
) -> None:
    nodes = {n.id: n for n in ir.nodes}
    sources = {nodes[e.from_].kind for e in ir.edges if e.to == node.id and e.from_ in nodes}
    zones = ir.placement.zones

    match node.kind:
        case "vm_group":
            entry = _entry(node, catalog, "compute", props["vcpu"], props["memory_gb"])
            names["size_product"], names["size_meter"] = entry["product"], entry["meter"]
            disk = max(UBUNTU_MIN_DISK_GB, props["os_disk_gb"])
            names["disk"] = _first(node, "premium disk", PREMIUM_DISKS, disk)[0]
        case "vm_single":
            entry = _entry(node, catalog, "compute", props["vcpu"], props["memory_gb"])
            names["size_product"], names["size_meter"] = entry["product"], entry["meter"]
            disk = max(UBUNTU_MIN_DISK_GB, props["os_disk_gb"])
            names["disk"] = _first(node, "premium disk", PREMIUM_DISKS, disk)[0]
        case "kubernetes":
            entry = _entry(node, catalog, "compute", props["node_vcpu"], props["node_memory_gb"])
            names["size_product"], names["size_meter"] = entry["product"], entry["meter"]
        case "container_service":
            cpu = container_app_cpu(props["vcpu"], props["memory_gb"])
            if cpu > 4:
                raise SizeError(f"{node.id}: a consumption app has at most 4 vCPU and 8 GiB")
            names["cpu"] = Decimal(str(cpu))
            names["behind_gateway"] = "load_balancer_http" in sources
        case "load_balancer_http":
            firewalled = bool(sources & {"waf", "cdn"})
            names["gateway_product"] = (
                f"Application Gateway {'WAF' if firewalled else 'Standard'} v2"
            )
            names["reserved_units"] = Decimal(max(zones, 1) * UNITS_PER_INSTANCE)
        case "function":
            billed = _first(node, "Flex Consumption instance", FLEX_MEMORY, props["memory_mb"])
            names["billed_mb"] = Decimal(billed)
            hundreds = -(-max(names["avg_duration_ms"], Decimal(1000)) // Decimal(100))
            names["billed_ms"] = hundreds * 100
        case "sql_database":
            engine = props["engine"]
            entry = _entry(node, catalog, f"database_{engine}", props["vcpu"], props["memory_gb"])
            multi = props["multi_zone"] and zones > 1
            title = ENGINES[engine]
            names["db_service"] = f"Azure Database for {title}"
            names["db_product"], names["db_sku"] = entry["product"], entry["sku"]
            names["db_vcores"] = Decimal(entry["vcpu"])
            names["db_nodes"] = Decimal(2 if multi else 1)
            names["db_note"] = " (standby assumed billed like the primary)" if multi else ""
            flex = "Flex Server" if engine == "postgresql" else "Flexible Server"
            names["db_storage_product"] = f"Azure Database for {title} {flex} Storage"
            names["db_storage"] = Decimal(
                _first(node, "storage size", POSTGRES_STORAGE_GB, props["storage_gb"])
                if engine == "postgresql"
                else props["storage_gb"]
            )
        case "nosql_database":
            policies = [
                catalog.resolve_props("backup_policy", nodes[e.from_].props)["retention_days"]
                for e in ir.edges
                if e.to == node.id and e.from_ in nodes and nodes[e.from_].kind == "backup_policy"
            ]
            tier = cosmos_backup_tier(
                policies[-1] if policies else None, props["point_in_time_recovery"]
            )
            names["backup_30_days"] = tier == "Continuous30Days"
            names["backup_7_days"] = tier == "Continuous7Days"
        case "cache":
            multi = props["multi_zone"] and zones > 1
            names["cache_sku"] = _first(node, "balanced Redis size", REDIS, props["memory_gb"])[0]
            names["cache_nodes"] = Decimal(2 if multi else 1)
            names["cache_note"] = " (both nodes assumed billed)" if multi else ""
        case "object_storage":
            redundancy = "ZRS" if zones > 1 else "LRS"
            names["blob_sku"] = f"Hot {redundancy}"
            names["blob_read"] = "Hot ZRS Read Operations" if zones > 1 else "Hot Read Operations"
        case "observability":
            # Log Analytics keeps at most 730 days interactively.
            names["retention_days"] = Decimal(min(props["log_retention_days"], 730))
        case "backup_policy":
            targets = [nodes[e.to] for e in ir.edges if e.from_ == node.id and e.to in nodes]
            database = next((t for t in targets if t.kind == "sql_database"), None)
            names["backup_service"] = names["backup_product"] = "none"
            if database is not None:
                engine = catalog.resolve_props(database.kind, database.props)["engine"]
                title = ENGINES[engine]
                names["backup_service"] = f"Azure Database for {title}"
                names["backup_product"] = (
                    f"Azure Database for {title} Flexible Server Backup Storage"
                )
