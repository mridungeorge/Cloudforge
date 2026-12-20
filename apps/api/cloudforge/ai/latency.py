"""Latency budget per entry point (AFR-07).

A budget, not a measurement: it adds the time stated on each part a request waits for. A part
with no stated time makes the answer unknown; nothing is assumed for it.
"""

from pydantic import BaseModel

from cloudforge.ai.graph import Design
from cloudforge.ai.models import AiNode


class Hop(BaseModel):
    node_id: str
    name: str
    ms: int | None
    source: str | None
    note: str | None = None


class PathLatency(BaseModel):
    entry: str
    hops: list[Hop]
    known_ms: int
    """The hops that have a figure, added up."""
    total_ms: int | None
    first_token_ms: int | None
    unknown: list[str]
    total_target_ms: int | None
    first_token_target_ms: int | None
    meets_total: bool | None
    meets_first_token: bool | None


class LatencyBudget(BaseModel):
    paths: list[PathLatency]
    assumptions: list[str] = [
        "Steps run one after another; steps that run in parallel make the real figure lower.",
        "A model's time is its time to first token plus its output tokens at its stated speed.",
        "First token is the total less the time the answering model spends writing.",
        "These are the figures stated on each part, not a measurement of this system.",
    ]


def _generation_ms(design: Design, node: AiNode) -> int | None:
    stated = node.latency
    if stated is None or stated.tokens_per_second is None:
        return None
    tokens: int = design.usage(node.id)["output_tokens_per_call"]
    return round(tokens / stated.tokens_per_second * 1000)


def _hop(design: Design, node: AiNode) -> Hop:
    stated = node.latency
    if stated is None:
        return Hop(node_id=node.id, name=node.name, ms=None, source=None, note="no figure stated")
    ms = stated.total_ms
    if ms is None and node.kind == "chat_model":
        writing = _generation_ms(design, node)
        if stated.first_token_ms is not None and writing is not None:
            calls = design.usage(node.id)["calls_per_request"]
            ms = round((stated.first_token_ms + writing) * calls)
    note = None if ms is not None else "the stated figure is incomplete"
    return Hop(node_id=node.id, name=node.name, ms=ms, source=stated.source, note=note)


def _answering(design: Design, path: list[AiNode]) -> AiNode | None:
    """The nearest streaming chat model that is not only a backup."""
    for node in path:
        if (
            node.kind == "chat_model"
            and design.props(node.id)["streaming"]
            and not design.is_fallback(node.id)
        ):
            return node
    return None


def budget(design: Design) -> LatencyBudget:
    need = design.ir.requirements
    paths = []
    for entry in design.entries():
        path = [
            n
            for n in design.reachable(entry.id)
            if design.catalog.kinds[n.kind].on_request_path
            and not design.is_fallback(n.id)
            and not (n.kind == "chat_model" and design.props(n.id)["batch"])
        ]
        hops = [_hop(design, n) for n in path if n.id != entry.id]
        unknown = [h.name for h in hops if h.ms is None]
        known = sum(h.ms for h in hops if h.ms is not None)
        total = None if unknown or not hops else known
        first = total
        answering = _answering(design, path)
        streams = design.props(entry.id).get("streaming", True)
        if total is not None and answering is not None and streams:
            writing = _generation_ms(design, answering)
            first = total - writing if writing is not None else total
        paths.append(
            PathLatency(
                entry=entry.id,
                hops=hops,
                known_ms=known,
                total_ms=total,
                first_token_ms=first,
                unknown=unknown,
                total_target_ms=need.latency_total_ms_p95,
                first_token_target_ms=need.latency_first_token_ms_p95,
                meets_total=None
                if total is None or need.latency_total_ms_p95 is None
                else total <= need.latency_total_ms_p95,
                meets_first_token=None
                if first is None or need.latency_first_token_ms_p95 is None
                else first <= need.latency_first_token_ms_p95,
            )
        )
    return LatencyBudget(paths=paths)
