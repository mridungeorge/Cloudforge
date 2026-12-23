"""Google Cloud names a recipe may use. Mirrors the choices the Google Cloud generator makes."""

import math
from decimal import Decimal
from typing import Any

from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.sizes import (
    SizeError,
    cloud_run_limits,
    cloud_sql_tier,
    instance_size,
    size_entry,
)
from cloudforge.ir.models import ArchitectureIR, Node

# A shared-core machine is billed for part of its two vCPUs and gets no committed price.
SHARED_CORE = {"e2-small": Decimal("0.5"), "e2-medium": Decimal(1)}
MIN_BOOT_DISK_GB = 10
BACKUP_SERVICES = {"sql_database": "Cloud SQL", "nosql_database": "Cloud Firestore"}
NAT_VM_CAP = 32  # the hourly rate stops growing at this many machines
REDIS_BANDS = ((4, "M1"), (10, "M2"), (35, "M3"), (100, "M4"), (300, "M5"))


def _machine(
    names: dict[str, Any], node: Node, catalog: Catalog, vcpu: float, memory: float
) -> None:
    name = instance_size(catalog.root, node, "compute", vcpu, memory, "gcp")
    entry = size_entry(catalog.root, "compute", name, "gcp")
    if entry is None or not name.startswith("e2-"):
        raise SizeError(f"{node.id}: no price details for size {name}")
    names["machine"] = name
    names["machine_vcpu"] = SHARED_CORE.get(name, Decimal(entry["vcpu"]))
    names["machine_memory"] = Decimal(str(entry["memory_gb"]))
    names["shared_core"] = name in SHARED_CORE


def _machines(ir: ArchitectureIR, catalog: Catalog) -> Decimal:
    """Virtual machines and cluster nodes behind the network's one NAT gateway."""
    total = Decimal(0)
    for node in ir.nodes:
        if node.kind == "vm_single":
            total += 1
        elif node.kind in ("vm_group", "kubernetes"):
            key = "avg_instances" if node.kind == "vm_group" else "avg_nodes"
            total += Decimal(str(catalog.resolve_usage(node.kind, node.usage)[key]))
    return total


def add_gcp_names(
    names: dict[str, Any],
    node: Node,
    ir: ArchitectureIR,
    catalog: Catalog,
    props: dict[str, Any],
) -> None:
    nodes = {n.id: n for n in ir.nodes}
    sources = {nodes[e.from_].kind for e in ir.edges if e.to == node.id and e.from_ in nodes}
    high_availability = bool(props.get("multi_zone")) and ir.placement.zones > 1

    match node.kind:
        case "vm_group" | "vm_single":
            _machine(names, node, catalog, props["vcpu"], props["memory_gb"])
            names["disk_gb"] = max(MIN_BOOT_DISK_GB, props["os_disk_gb"])
        case "kubernetes":
            _machine(names, node, catalog, props["node_vcpu"], props["node_memory_gb"])
        case "nat_egress":
            names["nat_machines"] = min(_machines(ir, catalog), Decimal(NAT_VM_CAP))
        case "container_service":
            cpu, memory = cloud_run_limits(node.id, props["vcpu"], props["memory_gb"])
            names["run_cpu"] = Decimal(cpu)
            number = Decimal(memory[:-2])
            names["run_memory"] = number if memory.endswith("Gi") else number / 1024
        case "sql_database":
            _, _, cpus, memory_mb = cloud_sql_tier(
                node.id, props["vcpu"], props["memory_gb"]
            ).split("-")
            engine = "PostgreSQL" if props["engine"] == "postgresql" else "MySQL"
            names["sql"] = f"{engine} {'regional' if high_availability else 'zonal'}"
            names["sql_cpus"] = Decimal(cpus)
            names["sql_memory"] = Decimal(memory_mb) / 1024
        case "cache":
            memory_gb = max(1, math.ceil(props["memory_gb"]))
            band = next((name for top, name in REDIS_BANDS if memory_gb <= top), None)
            if band is None:
                raise SizeError(f"{node.id}: Memorystore for Redis stops at 300 GB")
            names["redis"] = f"{'Standard' if high_availability else 'Basic'} {band}"
            names["redis_gb"] = Decimal(memory_gb)
        case "static_site":
            names["has_cdn"] = "cdn" in sources
        case "backup_policy":
            targets = [nodes[e.to].kind for e in ir.edges if e.from_ == node.id and e.to in nodes]
            names["backup_service"] = next(
                (BACKUP_SERVICES[t] for t in targets if t in BACKUP_SERVICES),
                "none",
            )
