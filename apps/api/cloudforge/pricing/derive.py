"""The names a recipe may use: props, usage, and facts derived from the design."""

from decimal import Decimal
from typing import Any

from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.sizes import addon_size, fargate_size, instance_size, rds_usage_size
from cloudforge.ir.models import INTERNET, ArchitectureIR, Node
from cloudforge.pricing.derive_azure import add_azure_names
from cloudforge.pricing.derive_gcp import add_gcp_names

BACKUP_TARGETS: dict[str, tuple[str, str]] = {
    "sql_database": ("AmazonRDS", "RDS:ChargedBackupUsage"),
    "nosql_database": ("AWSBackup", "WarmStorage-ByteHrs-DynamoDB"),
    "object_storage": ("AWSBackup", "WarmStorage-ByteHrs-S3"),
    "vm_single": ("AmazonEC2", "EBS:SnapshotUsage"),
}
# Usage that describes volume, scaled for the low and high estimate. Counts and hours are not.
SCALED = {
    "data_gb_month",
    "data_processed_gb_month",
    "requests_million_month",
    "queries_million_month",
    "messages_million_month",
    "events_million_month",
    "workflow_steps_month",
    "scanned_tb_month",
    "read_gb_month",
    "write_gb_month",
    "invocations_million_month",
    "reads_million_month",
    "writes_million_month",
    "storage_gb",
    "backup_storage_gb",
    "logs_ingested_gb_month",
    "api_calls_10k_month",
    "requests_10k_month",
    "requests_per_second_avg",
    "avg_instances",
    "avg_nodes",
}
CLAMPED = {
    "vm_group": ("avg_instances", "min_instances", "max_instances"),
    "container_service": ("avg_instances", "min_instances", "max_instances"),
    "kubernetes": ("avg_nodes", "min_nodes", "max_nodes"),
}


def context(
    node: Node, ir: ArchitectureIR, catalog: Catalog, factor: Decimal, cloud: str = "aws"
) -> dict[str, Any]:
    props = catalog.resolve_props(node.kind, node.props)
    usage = catalog.resolve_usage(node.kind, node.usage)
    names: dict[str, Any] = {**props, "zones": ir.placement.zones}
    for key, value in usage.items():
        number = Decimal(str(value))
        names[key] = number * factor if key in SCALED else number

    if node.kind in CLAMPED:
        average, low, high = CLAMPED[node.kind]
        names[average] = min(max(names[average], Decimal(props[low])), Decimal(props[high]))

    nodes = {n.id: n for n in ir.nodes}
    sources = [e.from_ for e in ir.edges if e.to == node.id]
    kinds_in = {nodes[s].kind if s in nodes else s for s in sources}
    names["data_in_gb"] = factor * sum(
        (Decimal(str(e.data_gb_month or 0)) for e in ir.edges if e.to == node.id), Decimal(0)
    )

    names |= addon_size(catalog.root, node.kind, str(props.get("size", "")))
    if cloud == "azure":
        add_azure_names(names, node, ir, catalog, props)
        return names
    if cloud == "gcp":
        add_gcp_names(names, node, ir, catalog, props)
        return names

    aws_region = catalog.regions[ir.placement.primary_region].aws
    match node.kind:
        case "vm_group" | "vm_single":
            names["size"] = instance_size(
                catalog.root, node, "compute", props["vcpu"], props["memory_gb"], region=aws_region
            )
        case "kubernetes":
            names["size"] = instance_size(
                catalog.root,
                node,
                "compute",
                props["node_vcpu"],
                props["node_memory_gb"],
                region=aws_region,
            )
        case "container_service":
            names["cpu_units"], names["memory_mib"] = fargate_size(
                node, props["vcpu"], props["memory_gb"]
            )
        case "sql_database":
            # Multi-AZ needs a second zone, as availability and the other clouds already assume.
            multi = props["multi_zone"] and ir.placement.zones > 1
            names["size"] = instance_size(
                catalog.root, node, "database", props["vcpu"], props["memory_gb"], region=aws_region
            )
            names["db_usage"] = "Multi-AZUsage" if multi else "InstanceUsage"
            names["db_usage_size"] = rds_usage_size(names["size"])
            names["db_storage"] = "RDS:Multi-AZ-GP3-Storage" if multi else "RDS:GP3-Storage"
            names["db_engine"] = "PostgreSQL" if props["engine"] == "postgresql" else "MySQL"
        case "cache":
            names["size"] = instance_size(
                catalog.root, node, "cache", 1, props["memory_gb"], region=aws_region
            )
            names["cache_nodes"] = 2 if props["multi_zone"] and ir.placement.zones > 1 else 1
        case "nat_egress":
            names["nat_count"] = ir.placement.zones if props["per_zone"] else 1
        case "load_balancer_http":
            names["public"] = bool(kinds_in & {INTERNET, "waf", "dns_zone", "cdn"})
        case "static_site":
            names["has_cdn"] = "cdn" in kinds_in
        case "waf":
            protects = {nodes[e.to].kind for e in ir.edges if e.from_ == node.id and e.to in nodes}
            is_global = "cdn" in protects
            names["waf_service"] = "awswaf" if is_global else "awswafRegional"
            names["waf_source"] = "global" if is_global else "region"
        case "backup_policy":
            targets = [nodes[e.to] for e in ir.edges if e.from_ == node.id and e.to in nodes]
            supported = [t for t in targets if t.kind in BACKUP_TARGETS]
            first = supported[0] if supported else None
            service, backup_usage = BACKUP_TARGETS[first.kind] if first else ("none", "none")
            names["backup_service"], names["backup_usage"] = service, backup_usage
            names["backup_attributes"] = {}
            if first and first.kind == "sql_database":
                engine = catalog.resolve_props(first.kind, first.props)["engine"]
                names["backup_attributes"] = {
                    "Database Engine": "PostgreSQL" if engine == "postgresql" else "MySQL"
                }
    return names
