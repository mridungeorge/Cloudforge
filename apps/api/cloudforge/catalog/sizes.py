"""Turn vCPU and memory into a provider size. Shared by the generator and the pricing engine."""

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
) -> str:
    """``overrides.<cloud>.instance_type`` wins; otherwise the first size that is big enough."""
    override = getattr(node.overrides, cloud).get("instance_type")
    if override is not None:
        if not (isinstance(override, str) and re.fullmatch(r"[A-Za-z0-9._\-]+", override)):
            raise SizeError(f"{node.id}: instance_type override is not a valid type")
        return override
    for entry in _ladders(catalog_root / "sizes" / f"{cloud}.yaml")[ladder]:
        if entry["vcpu"] >= vcpu and entry["memory_gb"] >= memory_gb:
            return str(entry["type"])
    raise SizeError(f"{node.id}: no {ladder} size has {vcpu} vCPU and {memory_gb} GB")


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
