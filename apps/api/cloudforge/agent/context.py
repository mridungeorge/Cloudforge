"""What the model sees: a static prompt that can be cached, and the design as it is now."""

import json
import re
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

from cloudforge.agent.patterns import load_patterns
from cloudforge.catalog.loader import Catalog
from cloudforge.deps import ROOT
from cloudforge.ir.models import ArchitectureIR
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
        "findings": [f"{f.severity} {f.lens} {f.rule_id}: {f.title}" for f in review.findings],
    }


def design_summary(ir: ArchitectureIR, catalog: Catalog | None = None) -> str:
    requirements = ir.requirements.model_dump(mode="json", exclude_none=True)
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
        "edges": [f"{e.from_} -> {e.to} {e.protocol}/{e.port} {e.exposure}" for e in ir.edges],
        "decisions": [f"{d.topic}: {d.choice}" for d in ir.decisions],
    }
    if catalog is not None:
        summary |= engine_summary(ir, catalog)
    # Names and decision text are user data; they cannot close the tag around them.
    return json.dumps(summary, separators=(",", ":")).replace("<", "\\u003c")
