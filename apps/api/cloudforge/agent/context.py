"""What the model sees: a static prompt that can be cached, and the design as it is now."""

import json
import re
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

from cloudforge.agent.patterns import load_patterns
from cloudforge.availability.engine import load_sla
from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.services import load_needs, load_supported
from cloudforge.deps import ROOT
from cloudforge.ir.models import ArchitectureIR
from cloudforge.pricing.freshness import oldest
from cloudforge.pricing.models import load_book
from cloudforge.priorities import ranked

PROMPTS = ROOT / "prompts"


@lru_cache
def load_prompt(task: str) -> tuple[str, str]:
    """Return the newest prompt for a task and its version, such as 'architect_turn.v1'."""

    def version(path: Path) -> int:
        match = re.fullmatch(rf"{task}\.v(\d+)", path.stem)
        return int(match[1]) if match else -1

    path = max(PROMPTS.glob(f"{task}.v*.md"), key=version)
    return path.read_text(encoding="utf-8"), path.stem


@lru_cache
def _figure_dates(root: Path) -> list[str]:
    lines = []
    for path in sorted((root / "prices").glob("*/*.json"), key=lambda p: p.parts):
        if book := load_book(root, path.parent.name, path.stem):
            lines.append(f"- {book.cloud} {book.region} prices: {oldest(book).date()}")
    for path in sorted((root / "sla").glob("*.yaml"), key=lambda p: p.parts):
        lines.append(f"- {path.stem} SLA figures: {load_sla(path)['checked_on']}")
    return lines


def data_dates(catalog: Catalog) -> str:
    """How current each source behind the tools is, so the model does not trust its memory."""
    lines = []
    for cloud, listed in catalog.services.items():
        lines.append(f"- {cloud} service list, {len(listed.services)} services: {listed.fetched}")
    lines += _figure_dates(catalog.root)
    priced = {path.name for path in (catalog.root / "prices").iterdir()}
    lines += [f"- {c}: no prices at all yet" for c in catalog.services if c not in priced]
    return "\n".join(lines)


_VENDOR = re.compile(r"^(?:Amazon|AWS|Azure|Microsoft|Google Cloud|Cloud) ")


def named_services(message: str, catalog: Catalog) -> list[dict[str, Any]]:
    """The provider services a message names, looked up by code: a model that does not search
    would otherwise say it does not know one that is listed."""
    supported = load_supported(catalog.root)
    found = []
    for cloud, listed in catalog.services.items():
        for service in listed.services:
            short = _VENDOR.sub("", service.name)
            names = {service.name, short, *service.aliases}
            # As written, so that an everyday word such as "batch" is not taken for a product.
            if not any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", message) for n in names):
                continue
            kind = supported[cloud].get(service.id)
            found.append(
                {
                    "cloud": cloud,
                    "id": service.id,
                    "name": service.name,
                    "what": service.summary,
                    "here": f"built as kind {kind}, with Terraform"
                    if kind
                    else "listed; can be placed as provider_service; no price or Terraform yet",
                }
            )
    return found[:8]


def system_blocks(catalog: Catalog, priorities: Sequence[str] = ()) -> list[dict[str, Any]]:
    prompt, _ = load_prompt("architect_turn")
    index = "\n".join(
        f"- {k.kind}: {k.title}" for k in sorted(catalog.kinds.values(), key=lambda k: k.kind)
    )
    patterns = "\n".join(f"- {p.id}: {p.use_when}" for p in load_patterns(catalog.root).values())
    regions = ", ".join(sorted(catalog.regions))
    text = f'{prompt}\n<catalog_index version="{catalog.version}">\n{index}\n'
    text += f"Region keys: {regions}\n</catalog_index>\n"
    text += f"<patterns>\n{patterns}\n</patterns>\n"
    needs = "\n".join(f"- {n.title}: {n.what}" for n in load_needs(catalog.root))
    text += f"<needs_index>\n{needs}\n</needs_index>\n"
    text += f"<data_dates>\n{data_dates(catalog)}\n</data_dates>\n"
    blocks: list[dict[str, Any]] = [
        {"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}
    ]
    if priorities:  # after the cached block, so ranking a design does not empty the cache
        lines = "\n".join(
            f"{rank}. {p.title}: {p.guidance}"
            for rank, p in enumerate(ranked(catalog, list(priorities)), 1)
        )
        blocks.append(
            {"type": "text", "text": f"<ranked_priorities>\n{lines}\n</ranked_priorities>"}
        )
    return blocks


def engine_summary(ir: ArchitectureIR, catalog: Catalog) -> dict[str, Any]:
    """Findings and totals from the engines, so the model starts each turn knowing them (brief
    section 17). Figures here come from the engines, so the reply may quote them."""
    from cloudforge.engines_api import price_book
    from cloudforge.review.engine import evaluate_design

    if not ir.nodes:
        return {}
    try:
        cost, availability, review = evaluate_design(ir, catalog, price_book(ir, catalog))
    except (ValueError, KeyError) as error:  # an unfinished design the engines cannot read yet
        return {"engines": f"not available yet: {error}"}
    totals: dict[str, Any] = {
        "cloud": availability.cloud,
        "availability_pct": str(availability.composite_pct),
        "target_pct": str(availability.target_pct) if availability.target_pct else None,
        "meets_target": availability.meets_target,
    }
    if cost is not None:
        totals["monthly_usd"] = {k: str(v) for k, v in cost.totals.model_dump().items()}
        totals["range_usd"] = [str(cost.low), str(cost.high)]
    return {
        "totals": {k: v for k, v in totals.items() if v is not None},
        "findings": [
            f"{f.severity} {f.lens} {f.rule_id}"
            + (f" on {f.node_id}" if f.node_id else "")
            + f": {f.title}. {f.detail}"
            for f in review.findings
        ],
        "advice": advice(ir, catalog),
    }


def advice(ir: ArchitectureIR, catalog: Catalog) -> dict[str, Any]:
    """Measured suggestions for this design, so an answer about it never rests on memory alone."""
    from cloudforge.engines_api import price_book
    from cloudforge.suggest import difference, suggest

    found = suggest(ir, catalog, price_book(ir, catalog), "aws")
    return {
        "measured_changes": [
            {"change": s.title, "node": s.node_id, "gives_up": s.trade_offs}
            | difference(found.now, s.after, found.currency)
            for s in found.suggestions
        ],
        "other_needs_worth_raising": [
            f"{i.title}, for example {i.services[0].name}: {i.benefit}" for i in found.ideas
        ],
    }


def _connections(ir: ArchitectureIR) -> tuple[list[str], list[str]]:
    """Who calls whom, and where each firewall is attached.

    A firewall is drawn as "internet -> waf -> cdn", but in every cloud it is attached to the part
    it protects and is not a hop before it. Shown as drawn, models call the order a mistake."""
    walls = {n.id for n in ir.nodes if n.kind == "waf"}
    guarded = {e.to: e.from_ for e in ir.edges if e.from_ in walls}
    calls = [
        f"{e.from_} -> {e.to} {e.protocol}/{e.port} {e.exposure}"
        for e in ir.edges
        if not {e.from_, e.to} & walls
    ]
    calls += [
        f"{e.from_} -> {to} {e.protocol}/{e.port} {e.exposure}, filtered by {wall}"
        for to, wall in guarded.items()
        for e in ir.edges
        if e.to == wall
    ]
    attached = [
        f"{wall} is attached to {to}: it filters every request that reaches {to}. This is the "
        f"right place for it. The diagram and the tools write it as {wall} -> {to}."
        for to, wall in guarded.items()
    ]
    return calls, attached


def design_summary(ir: ArchitectureIR, catalog: Catalog | None = None) -> str:
    requirements = ir.requirements.model_dump(mode="json", exclude_none=True)
    calls, attached = _connections(ir)
    summary = {
        "requirements": {k: v for k, v in requirements.items() if v != []},
        "placement": ir.placement.model_dump(mode="json", exclude_none=True),
        "nodes": [
            {
                k: v
                for k, v in (
                    ("id", n.id),
                    ("kind", n.kind),
                    ("parent", n.parent),
                    ("props", n.props),
                    ("usage", n.usage),
                )
                if v
            }
            for n in ir.nodes
        ],
        "edges": calls,
        "firewalls": attached,
        "decisions": [f"{d.topic}: {d.choice}" for d in ir.decisions],
    }
    if catalog is not None:
        # Settings left at their default matter to a question as much as chosen ones.
        summary["settings_in_full"] = {
            n.id: catalog.resolve_props(n.kind, n.props)
            for n in ir.nodes
            if n.kind in catalog.kinds and catalog.kinds[n.kind].props
        }
        policies = {n.id for n in ir.nodes if n.kind == "backup_policy"}
        summary["backed_up"] = sorted({e.to for e in ir.edges if e.from_ in policies})
        summary |= engine_summary(ir, catalog)
    # Names and decision text are user data; they cannot close the tag around them.
    return json.dumps(summary, separators=(",", ":")).replace("<", "\\u003c")
