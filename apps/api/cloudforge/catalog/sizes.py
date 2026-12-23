"""Turn vCPU and memory into a provider size. Shared by the generator and the pricing engine."""

import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from cloudforge.ir.models import Node

FARGATE = {
    256: [512, 1024, 2048],
    512: list(range(1024, 4097, 1024)),
    1024: list(range(2048, 8193, 1024)),
    2048: list(range(4096, 16385, 1024)),
    4096: list(range(8192, 30721, 1024)),
    8192: list(range(16384, 61441, 4096)),
    16384: list(range(32768, 122881, 8192)),
}


# Azure rounding rules shared by the generator and the pricing engine.
FLEX_MEMORY = (512, 2048, 4096)
# Azure Managed Redis balanced SKUs and the memory each holds, in GB.
REDIS = (("B1", 1), ("B3", 3), ("B5", 6), ("B10", 12), ("B20", 24), ("B50", 60))
POSTGRES_STORAGE_GB = (32, 64, 128, 256, 512, 1024, 2048, 4096, 8192, 16384)
# Premium SSD tiers: (name, size in GiB).
PREMIUM_DISKS = (
    ("P4", 32),
    ("P6", 64),
    ("P10", 128),
    ("P15", 256),
    ("P20", 512),
    ("P30", 1024),
    ("P40", 2048),
    ("P50", 4096),
)
UBUNTU_MIN_DISK_GB = 30


def container_app_cpu(vcpu: float, memory_gb: float) -> float:
    """Consumption apps pair each vCPU with 2 GiB, in quarter-vCPU steps."""
    return math.ceil(max(vcpu, memory_gb / 2) * 4) / 4


def cosmos_backup_tier(retention_days: int | None, point_in_time_recovery: bool) -> str | None:
    if retention_days is not None:
        return "Continuous7Days" if retention_days <= 7 else "Continuous30Days"
    return "Continuous30Days" if point_in_time_recovery else None


class SizeError(Exception):
    """No size fits. The message names the node."""


def cloud_run_limits(node_id: str, vcpu: float, memory_gb: float) -> tuple[str, str]:
    """Whole-vCPU sizes with up to 4 GiB of memory for each vCPU."""
    memory_mib = max(512, math.ceil(memory_gb * 1024))
    for cpu in (1, 2, 4, 8):
        if cpu >= vcpu and memory_mib <= cpu * 4096:
            whole = memory_mib % 1024 == 0
            return str(cpu), f"{memory_mib // 1024}Gi" if whole else f"{memory_mib}Mi"
    raise SizeError(f"{node_id}: Cloud Run offers at most 8 vCPU with 32 GiB")


def cloud_sql_tier(node_id: str, vcpu: int, memory_gb: float) -> str:
    """Custom machine: 1 or an even number of vCPUs, 0.9 to 6.5 GB each, in 256 MB steps."""
    cpus = 1 if vcpu <= 1 else vcpu + vcpu % 2
    while True:
        least = max(3840, math.ceil(cpus * 0.9 * 1024 / 256) * 256)
        memory_mb = max(least, math.ceil(memory_gb * 1024 / 256) * 256)
        if memory_mb <= cpus * 6.5 * 1024:
            break
        cpus = 2 if cpus == 1 else cpus + 2
    if cpus > 96:
        raise SizeError(f"{node_id}: no Cloud SQL machine holds {memory_gb} GB")
    return f"db-custom-{cpus}-{memory_mb}"


def rds_usage_size(instance_class: str) -> str:
    """How the RDS price file names an instance class in its usage type: `xlarge` is written
    `xl` (db.m7g.xlarge is `InstanceUsage:db.m7g.xl`, db.m7g.4xlarge is `db.m7g.4xl`)."""
    return re.sub(r"xlarge$", "xl", instance_class)


# The usage type each AWS ladder's sizes appear under in the price feed.
_AWS_USAGE = {
    "compute": lambda t: f"BoxUsage:{t}",
    "database": lambda t: f"InstanceUsage:{rds_usage_size(t)}",
    "cache": lambda t: f"NodeUsage:{t}",
}


@lru_cache
def _offered(path: Path) -> frozenset[str] | None:
    if not path.is_file():
        return None
    book = json.loads(path.read_text("utf-8"))
    return frozenset(s["usage"] for s in book["skus"] if s["price_type"] == "on_demand")


def offered(catalog_root: Path, ladder: str, type_: str, cloud: str, region: str | None) -> bool:
    """Whether the region's price feed sells this size. Without a price book (or for a cloud
    whose ladder is not checked against the feed) every size counts as offered."""
    if cloud != "aws" or region is None or ladder not in _AWS_USAGE:
        return True
    usages = _offered(catalog_root / "prices" / "aws" / f"{region}.json")
    return usages is None or _AWS_USAGE[ladder](type_) in usages


@lru_cache
def _ladders(path: Path) -> dict[str, list[dict[str, Any]]]:
    data: dict[str, list[dict[str, Any]]] = yaml.safe_load(path.read_text("utf-8"))
    return data


def instance_size(
    catalog_root: Path,
    node: Node,
    ladder: str,
    vcpu: float,
    memory_gb: float,
    cloud: str = "aws",
    region: str | None = None,
) -> str:
    """``overrides.<cloud>.instance_type`` wins; otherwise the first size that is big enough
    and that the region's price feed offers (``region`` is the provider's region name)."""
    override = getattr(node.overrides, cloud).get("instance_type")
    if override is not None:
        if not (isinstance(override, str) and re.fullmatch(r"[A-Za-z0-9._\-]+", override)):
            raise SizeError(f"{node.id}: instance_type override is not a valid type")
        return override
    for entry in _ladders(catalog_root / "sizes" / f"{cloud}.yaml")[ladder]:
        big_enough = entry["vcpu"] >= vcpu and entry["memory_gb"] >= memory_gb
        if big_enough and offered(catalog_root, ladder, str(entry["type"]), cloud, region):
            return str(entry["type"])
    where = f" in {region}" if region else ""
    raise SizeError(f"{node.id}: no {ladder} size{where} has {vcpu} vCPU and {memory_gb} GB")


def size_entry(catalog_root: Path, ladder: str, type_: str, cloud: str) -> dict[str, Any] | None:
    return next(
        (
            e
            for e in _ladders(catalog_root / "sizes" / f"{cloud}.yaml")[ladder]
            if e["type"] == type_
        ),
        None,
    )


def fargate_size(node: Node, vcpu: float, memory_gb: float) -> tuple[int, int]:
    for cpu, memories in FARGATE.items():
        if cpu >= vcpu * 1024:
            for memory in memories:
                if memory >= memory_gb * 1024:
                    return cpu, memory
    raise SizeError(f"{node.id}: no Fargate size has {vcpu} vCPU and {memory_gb} GB")


@lru_cache
def _addon_sizes(path: Path) -> dict[str, dict[str, dict[str, Any]]]:
    data: dict[str, dict[str, dict[str, Any]]] = yaml.safe_load(path.read_text("utf-8"))
    return data


def addon_size(root: Path, kind: str, size: str) -> dict[str, Any]:
    """What small, medium or large is for an add-on part; empty for one without sizes."""
    return dict(_addon_sizes(root / "sizes" / "addons.yaml").get(kind, {}).get(size, {}))
