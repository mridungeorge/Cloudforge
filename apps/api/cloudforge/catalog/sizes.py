"""Turn vCPU and memory into a provider size. Shared by the generator and the pricing engine."""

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


def fargate_size(node: Node, vcpu: float, memory_gb: float) -> tuple[int, int]:
    for cpu, memories in FARGATE.items():
        if cpu >= vcpu * 1024:
            for memory in memories:
                if memory >= memory_gb * 1024:
                    return cpu, memory
    raise SizeError(f"{node.id}: no Fargate size has {vcpu} vCPU and {memory_gb} GB")
