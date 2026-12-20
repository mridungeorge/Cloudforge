"""The design this project was generated from: config/design.json and config/models.yaml.

Limits, model ids and settings are read from those files. Nothing here is a constant.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
# Edges a request waits for, in the order the design lists them.
CALLS = ("request", "context", "tool_call", "audio")


@dataclass(frozen=True)
class Node:
    id: str
    kind: str
    name: str
    props: dict[str, Any]


@dataclass(frozen=True)
class Edge:
    source: str
    target: str
    carries: str


@dataclass(frozen=True)
class ModelSettings:
    node: str
    model: str | None
    title: str
    # USD per million tokens when the platform publishes a price, else None.
    input_usd: float | None
    output_usd: float | None


class Design:
    def __init__(self, root: Path = ROOT) -> None:
        self.root = root
        raw = json.loads((root / "config" / "design.json").read_text("utf-8"))
        self.name: str = raw["name"]
        self.nodes = {
            n["id"]: Node(n["id"], n["kind"], n["name"], n["props"]) for n in raw["nodes"]
        }
        self.edges = [Edge(e["from"], e["to"], e["carries"]) for e in raw["edges"]]
        models = yaml.safe_load((root / "config" / "models.yaml").read_text("utf-8"))
        self.lens: str = models["lens"]
        self.models = {m["node"]: ModelSettings(**m) for m in models["models"]}

    def of(self, *kinds: str) -> list[Node]:
        return [n for n in self.nodes.values() if n.kind in kinds]

    def callees(self, node_id: str, *kinds: str, carries: tuple[str, ...] = CALLS) -> list[Node]:
        found = [
            self.nodes[e.target] for e in self.edges if e.source == node_id and e.carries in carries
        ]
        return [n for n in found if not kinds or n.kind in kinds]

    def entries(self) -> list[Node]:
        return [self.nodes[e.target] for e in self.edges if e.source == "user"]

    def fallback_of(self, node_id: str) -> Node | None:
        found = self.callees(node_id, carries=("fallback",))
        return found[0] if found else None
