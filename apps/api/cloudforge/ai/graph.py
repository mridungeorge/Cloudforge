"""Walking an AI design: who calls whom on the way to an answer."""

from typing import Any

from cloudforge.ai.catalog import AiCatalog
from cloudforge.ai.models import CALLS, USER, AiIR, AiNode


class Design:
    """A design with its catalog defaults applied, for the engines and the rules."""

    def __init__(self, ir: AiIR, catalog: AiCatalog) -> None:
        self.ir = ir
        self.catalog = catalog
        self.nodes: dict[str, AiNode] = {n.id: n for n in ir.nodes}
        self._props: dict[str, dict[str, Any]] = {}
        self._usage: dict[str, dict[str, Any]] = {}

    def props(self, node_id: str) -> dict[str, Any]:
        if node_id not in self._props:
            node = self.nodes[node_id]
            self._props[node_id] = self.catalog.resolve_props(node.kind, node.props)
        return self._props[node_id]

    def usage(self, node_id: str) -> dict[str, Any]:
        if node_id not in self._usage:
            node = self.nodes[node_id]
            self._usage[node_id] = self.catalog.resolve_usage(node.kind, node.usage)
        return self._usage[node_id]

    def of(self, *kinds: str) -> list[AiNode]:
        return [n for n in self.ir.nodes if n.kind in kinds]

    def has(self, *kinds: str) -> bool:
        return any(n.kind in kinds for n in self.ir.nodes)

    def callees(self, node_id: str, carries: frozenset[str] = CALLS) -> list[AiNode]:
        return [
            self.nodes[e.to]
            for e in self.ir.edges
            if e.from_ == node_id and e.carries in carries and e.to in self.nodes
        ]

    def callers(self, node_id: str, carries: frozenset[str] = CALLS) -> list[AiNode]:
        return [
            self.nodes[e.from_]
            for e in self.ir.edges
            if e.to == node_id and e.carries in carries and e.from_ in self.nodes
        ]

    def entries(self) -> list[AiNode]:
        """Where callers come in."""
        return [self.nodes[e.to] for e in self.ir.edges if e.from_ == USER and e.to in self.nodes]

    def reachable(self, start: str) -> list[AiNode]:
        """Everything a request entering at ``start`` can touch, nearest first."""
        seen, queue, found = {start}, [start], []
        while queue:
            current = queue.pop(0)
            found.append(self.nodes[current])
            for node in self.callees(current):
                if node.id not in seen:
                    seen.add(node.id)
                    queue.append(node.id)
        return found

    def on_request_path(self) -> set[str]:
        """Ids of the parts some request waits for."""
        return {
            n.id
            for entry in self.entries()
            for n in self.reachable(entry.id)
            if self.catalog.kinds[n.kind].on_request_path
        }

    def fallback_of(self, node_id: str) -> AiNode | None:
        backups = self.callees(node_id, frozenset({"fallback"}))
        return backups[0] if backups else None

    def is_fallback(self, node_id: str) -> bool:
        return bool(self.callers(node_id, frozenset({"fallback"})))
