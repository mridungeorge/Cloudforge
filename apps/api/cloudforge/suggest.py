"""Suggestions for a design: what to change or add, why, and what it costs (Decision 249).

Three kinds. A *change* swaps or adds supported parts and a *fix* is what a review finding offers;
both are made on a copy of the design and measured by the pricing, availability and review engines.
An *idea* names other services by need; it has no figures, and says so. The words come from
``advice/suggestions.yaml``. No model takes part.
"""

from collections.abc import Callable, Iterator
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.models import PROVIDER_SERVICE
from cloudforge.catalog.services import load_needs
from cloudforge.generate.addons import builds
from cloudforge.ir.models import INTERNET, ArchitectureIR, Edge, Node
from cloudforge.ir.ops import OpError, OpList, apply_ops
from cloudforge.pricing.models import PriceBook
from cloudforge.review.engine import Finding, evaluate_design

Ops = list[dict[str, Any]]
MAX_MEASURED = 12  # each one prices and reviews the whole design again
COMPUTE = {"vm_single", "vm_group", "container_service", "kubernetes", "function"}
SERVERS = {"vm_single", "vm_group"}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChangeText(_Model):
    title: str
    benefits: list[str]
    trade_offs: list[str]


class IdeaText(_Model):
    need: str
    when: str
    benefit: str
    trade_off: str


class AdviceFile(_Model):
    checked: str
    changes: dict[str, ChangeText]
    ideas: list[IdeaText]


class Figures(BaseModel):
    monthly: Decimal | None
    complete: bool
    availability_pct: Decimal | None
    high: int
    medium: int
    low: int


class Suggestion(BaseModel):
    id: str
    kind: Literal["change", "fix"]
    node_id: str | None
    title: str
    benefits: list[str]
    trade_offs: list[str]
    after: Figures
    ops: Ops


class IdeaService(BaseModel):
    id: str
    name: str
    summary: str
    url: str


class Idea(BaseModel):
    need: str
    title: str
    what: str
    benefit: str
    trade_off: str
    services: list[IdeaService]
    supported: bool
    """Adding it adds a part this app builds, not only a labelled box."""
    ops: Ops


class Suggestions(BaseModel):
    currency: str | None
    now: Figures
    suggestions: list[Suggestion]
    ideas: list[Idea]


@lru_cache
def load_advice(root: Path) -> AdviceFile:
    text = (root / "advice" / "suggestions.yaml").read_text(encoding="utf-8")
    return AdviceFile.model_validate(yaml.safe_load(text))


# -- changes -------------------------------------------------------------------------------------


def _connect(edge: Edge, **ends: str) -> dict[str, Any]:
    body = edge.model_dump(by_alias=True, exclude_none=True)
    return {"op": "connect", **body, **{k.rstrip("_"): v for k, v in ends.items()}}


def replace_node(ir: ArchitectureIR, node: Node, kind: str, props: dict[str, Any],
             usage: dict[str, Any]) -> Ops:  # fmt: skip
    """The same node with another kind: its id, name, place and connections stay."""
    ops: Ops = [{"op": "remove_node", "id": node.id}]
    ops.append({"op": "add_node", "id": node.id, "kind": kind, "name": node.name,
                "parent": node.parent, "props": props})  # fmt: skip
    if usage:
        ops.append({"op": "update_node", "id": node.id, "usage": usage})
    return ops + [_connect(e) for e in ir.edges if node.id in (e.from_, e.to)]


def _servers_to_containers(ir: ArchitectureIR, catalog: Catalog) -> Iterator[tuple[Node, Ops]]:
    for node in (n for n in ir.nodes if n.kind in SERVERS):
        p = catalog.resolve_props(node.kind, node.props)
        u = catalog.resolve_usage(node.kind, node.usage)
        few, most = p.get("min_instances", 1), p.get("max_instances", 2)
        yield (
            node,
            replace_node(
                ir, node, "container_service",
                {"vcpu": p["vcpu"], "memory_gb": p["memory_gb"], "min_instances": few,
                 "max_instances": most},
                {"avg_instances": u.get("avg_instances", 1),
                 "hours_per_month": u["hours_per_month"]},
            ),
        )  # fmt: skip


def _cluster_to_containers(ir: ArchitectureIR, catalog: Catalog) -> Iterator[tuple[Node, Ops]]:
    for node in (n for n in ir.nodes if n.kind == "kubernetes"):
        p = catalog.resolve_props(node.kind, node.props)
        u = catalog.resolve_usage(node.kind, node.usage)
        yield (
            node,
            replace_node(
                ir, node, "container_service",
                {"vcpu": p["node_vcpu"], "memory_gb": p["node_memory_gb"],
                 "min_instances": p["min_nodes"], "max_instances": p["max_nodes"]},
                {"avg_instances": u["avg_nodes"], "hours_per_month": u["hours_per_month"]},
            ),
        )  # fmt: skip


def _one_server_to_group(ir: ArchitectureIR, catalog: Catalog) -> Iterator[tuple[Node, Ops]]:
    for node in (n for n in ir.nodes if n.kind == "vm_single"):
        p = catalog.resolve_props(node.kind, node.props)
        yield node, replace_node(ir, node, "vm_group", dict(p), dict(node.usage))


def _add_cache(ir: ArchitectureIR, catalog: Catalog) -> Iterator[tuple[Node, Ops]]:
    kinds = {n.id: n.kind for n in ir.nodes}
    if "cache" in kinds.values():
        return
    for node in (n for n in ir.nodes if n.kind == "sql_database"):
        callers = [e.from_ for e in ir.edges if e.to == node.id and kinds.get(e.from_) in COMPUTE]
        if callers:
            add = {"op": "add_node", "id": "suggested_cache", "kind": "cache",
                   "name": f"{node.name} cache"[:200], "parent": node.parent}  # fmt: skip
            yield (
                node,
                [add] + [{"op": "connect", "from": c, "to": "suggested_cache", "protocol": "tcp",
                          "port": 6379, "exposure": "private"} for c in callers],
            )  # fmt: skip


def _in_front(ir: ArchitectureIR, kind: str, name: str, of: set[str]) -> Iterator[tuple[Node, Ops]]:
    """Put one new part between the internet and what it reaches today."""
    if any(n.kind == kind for n in ir.nodes):
        return
    nodes = {n.id: n for n in ir.nodes}
    for edge in ir.edges:
        if edge.from_ == INTERNET and nodes[edge.to].kind in of:
            new = f"suggested_{kind}"
            yield (
                nodes[edge.to],
                [
                    {"op": "add_node", "id": new, "kind": kind, "name": name},
                    {"op": "disconnect", "from": INTERNET, "to": edge.to},
                    _connect(edge, to=new),
                    _connect(edge, from_=new) | {"exposure": "private"},
                ],
            )


CHANGES: dict[str, Callable[[ArchitectureIR, Catalog], Iterator[tuple[Node, Ops]]]] = {
    "servers_to_containers": _servers_to_containers,
    "cluster_to_containers": _cluster_to_containers,
    "one_server_to_group": _one_server_to_group,
    "add_cache": _add_cache,
    "add_cdn": lambda ir, _: _in_front(ir, "cdn", "CDN", {"load_balancer_http"}),
    "add_waf": lambda ir, _: _in_front(ir, "waf", "WAF", {"load_balancer_http", "cdn"}),
}


# -- ideas ---------------------------------------------------------------------------------------


def _conditions(ir: ArchitectureIR) -> set[str]:
    kinds = {n.kind for n in ir.nodes}
    by_id = {n.id: n for n in ir.nodes}
    production = ir.project.environment == "prod"
    public = any(e.from_ == INTERNET for e in ir.edges)
    services = {"object_storage", "queue", "pubsub_topic", "secrets", "nosql_database"}
    private_calls = any(
        e.from_ in by_id
        and by_id[e.from_].parent
        and by_id[e.from_].kind in COMPUTE
        and by_id[e.to].kind in services
        for e in ir.edges
    )
    found = {
        "public_app": public and bool(kinds & COMPUTE),
        "production": production and bool(kinds),
        "production_public": production and public,
        "private_compute_uses_services": private_calls,
        "containers": bool(kinds & {"container_service", "kubernetes"}),
        "has_compute": bool(kinds & COMPUTE),
        "sql_app": "sql_database" in kinds and bool(kinds & COMPUTE),
        "queue_and_functions": {"queue", "function"} <= kinds,
        "messaging": bool(kinds & {"queue", "pubsub_topic"}),
        "servers": "vm_group" in kinds,
        "servers_in_production": production and bool(kinds & SERVERS),
    }
    return {name for name, holds in found.items() if holds}


def _ideas(ir: ArchitectureIR, catalog: Catalog, cloud: str) -> list[Idea]:
    holds = _conditions(ir)
    needs = {n.id: n for n in load_needs(catalog.root)}
    listed = {s.id: s for s in catalog.services[cloud].services}
    placed = {(c, n.props.get(c)) for n in ir.nodes if n.kind == PROVIDER_SERVICE
              for c in ("aws", "azure", "gcp")}  # fmt: skip
    kinds = {n.kind for n in ir.nodes}
    ideas = []
    for text in load_advice(catalog.root).ideas:
        need = needs[text.need]
        ids: list[str] = getattr(need, cloud)
        met = need.kind in kinds or any(
            (c, i) in placed for c in ("aws", "azure", "gcp") for i in getattr(need, c)
        )
        if text.when not in holds or not ids or met:
            continue
        props = {c: getattr(need, c)[0] for c in ("aws", "azure", "gcp") if getattr(need, c)}
        ideas.append(
            Idea(
                need=need.id,
                title=need.title,
                what=need.what,
                benefit=text.benefit,
                trade_off=text.trade_off,
                services=[
                    IdeaService(**listed[i].model_dump(include={"id", "name", "summary", "url"}))
                    for i in ids
                ],
                supported=need.kind is not None and builds(need.kind, cloud),
                ops=[
                    {"op": "add_node", "kind": need.kind, "name": need.title}
                    if need.kind
                    else {
                        "op": "add_node",
                        "kind": PROVIDER_SERVICE,
                        "name": listed[ids[0]].name,
                        "props": props,
                    }
                ],
            )
        )  # fmt: skip
    return ideas


# -- together ------------------------------------------------------------------------------------


def measure(
    design: ArchitectureIR, catalog: Catalog, book: PriceBook | None, cloud: str
) -> tuple[Figures, str | None, list[Finding]]:
    """The engines' figures for one design, its currency and its findings."""
    cost, availability, review = evaluate_design(design, catalog, book, cloud)
    figures = Figures(
        monthly=cost.totals.on_demand if cost else None,
        complete=bool(cost and cost.complete),
        availability_pct=availability.composite_pct,
        high=review.high,
        medium=review.medium,
        low=review.low,
    )
    return figures, cost.currency if cost else None, review.findings


def suggest(
    ir: ArchitectureIR, catalog: Catalog, book: PriceBook | None, cloud: str
) -> Suggestions:
    now, currency, findings = measure(ir, catalog, book, cloud)
    advice = load_advice(catalog.root).changes
    wanted: list[tuple[str, Literal["change", "fix"], str | None, ChangeText, Ops]] = []
    for finding in findings:
        if finding.fix:
            text = ChangeText(title=finding.title, benefits=[finding.detail], trade_offs=[])
            key = f"fix-{finding.rule_id}-{finding.node_id or 'design'}"
            wanted.append((key, "fix", finding.node_id, text, finding.fix))
    for name, make in CHANGES.items():
        for node, ops in make(ir, catalog):
            text = advice[name].model_copy(
                update={"title": advice[name].title.format(name=node.name)}
            )
            wanted.append((f"{name}-{node.id}", "change", node.id, text, ops))

    suggestions = []
    for key, kind, node_id, text, ops in wanted[:MAX_MEASURED]:
        try:
            changed = apply_ops(ir, OpList.validate_python(ops), catalog)
            after = measure(changed, catalog, book, cloud)[0]
        except OpError:  # this design would not accept it, so it is not advice
            continue
        suggestions.append(
            Suggestion(id=key, kind=kind, node_id=node_id, title=text.title,
                       benefits=text.benefits, trade_offs=text.trade_offs, after=after, ops=ops)
        )  # fmt: skip

    def worth(s: Suggestion) -> tuple[int, int, Decimal]:
        """Fewer serious findings first, then fewer findings, then the larger saving."""
        saving = (s.after.monthly or Decimal(0)) - (now.monthly or Decimal(0))
        return (s.after.high - now.high, s.after.medium - now.medium, saving)

    suggestions.sort(key=worth)
    return Suggestions(
        currency=currency, now=now, suggestions=suggestions, ideas=_ideas(ir, catalog, cloud)
    )


def difference(before: Figures, after: Figures, currency: str | None) -> dict[str, Any]:
    """What changed, already worked out: a model may quote these but not do the sum itself."""
    found: dict[str, Any] = {}
    if before.monthly is None or after.monthly is None:
        found["cost"] = "no price here yet"
    else:
        change = after.monthly - before.monthly
        share = f", {abs(change) / before.monthly * 100:.0f}% " if before.monthly else ", "
        word = "more" if change > 0 else "less"
        found["cost"] = (
            f"{currency} {abs(change)} a month {word}{share.rstrip()} ({currency} "
            f"{before.monthly} to {currency} {after.monthly})"
            if change
            else f"the same, {currency} {after.monthly} a month"
        )
    was, now = (
        "unknown" if f.availability_pct is None else f"{f.availability_pct}%"
        for f in (before, after)
    )
    if was == now:
        stays = "not known: a part has no published SLA" if now == "unknown" else f"stays {now}"
        found["availability"] = stays
    else:
        found["availability"] = f"{was} to {now}"
    found["findings"] = (
        f"high {before.high} to {after.high}, medium {before.medium} to {after.medium}, "
        f"low {before.low} to {after.low}"
    )
    return found
