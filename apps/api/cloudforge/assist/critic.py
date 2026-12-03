"""design_critic: an independent review of a finished design, as an evaluator-optimizer.

The critic reads the design with its engine results and rule findings. Code then checks each
finding: it must name nodes that exist and must not state a figure. Bad findings go back once with
the reasons; whatever is still bad after the second call is dropped. The critic never edits the
design; its findings feed the review panel.
"""

import json
from dataclasses import dataclass, field
from typing import Any, get_args

from cloudforge.agent.context import design_summary
from cloudforge.agent.guard import figures
from cloudforge.assist import data, strict, system
from cloudforge.catalog.loader import Catalog
from cloudforge.engines_api import price_book
from cloudforge.ir.models import ArchitectureIR
from cloudforge.llm.client import LLMClient, Turn
from cloudforge.llm.config import TaskName
from cloudforge.review.engine import Lens, Severity, evaluate_design

TASK: TaskName = "design_critic"
MAX_LOOPS = 2
MAX_FINDINGS = 8
SCHEMA = strict(
    {
        "findings": {
            "type": "array",
            "items": strict(
                {
                    "title": {"type": "string"},
                    "detail": {"type": "string"},
                    "lens": {"type": "string", "enum": list(get_args(Lens))},
                    "severity": {"type": "string", "enum": list(get_args(Severity))},
                    "node_ids": {"type": "array", "items": {"type": "string"}},
                }
            ),
        }
    }
)


@dataclass
class CriticFinding:
    title: str
    detail: str
    lens: str
    severity: str
    node_ids: list[str]


@dataclass
class Critique:
    findings: list[CriticFinding] = field(default_factory=list)
    dropped: int = 0
    turns: list[Turn] = field(default_factory=list)
    prompt_version: str = ""


def _context(ir: ArchitectureIR, catalog: Catalog) -> str:
    cost, availability, review = evaluate_design(ir, catalog, price_book(ir, catalog))
    engines = {
        "monthly_on_demand_usd": str(cost.totals.on_demand) if cost else None,
        "availability_target_pct": availability.target_pct and str(availability.target_pct),
        "composite_pct": availability.composite_pct and str(availability.composite_pct),
        "meets_target": availability.meets_target,
        "rto_met": availability.rto_met,
        "single_points_of_failure": availability.single_points_of_failure,
    }
    rules = [
        f"{f.severity} {f.rule_id} on {f.node_id or 'design'}: {f.title}" for f in review.findings
    ]
    return "\n".join(
        [
            data("design", design_summary(ir)),
            data("engine_results", json.dumps(engines, default=str)),
            data("rule_findings", "\n".join(rules) or "none"),
        ]
    )


def _problems(item: dict[str, Any], nodes: set[str]) -> list[str]:
    problems = []
    unknown = [n for n in item.get("node_ids", []) if n not in nodes]
    if unknown:
        problems.append(f"names nodes that are not in the design: {', '.join(unknown)}")
    stated = [f.text for f in figures(f"{item.get('title', '')} {item.get('detail', '')}")]
    if stated:
        problems.append(f"states figures, which must come from the engines: {', '.join(stated)}")
    lens, severity = item.get("lens"), item.get("severity")
    if lens not in get_args(Lens) or severity not in get_args(Severity):
        problems.append("has a lens or severity outside the allowed values")
    return problems


def critique(llm: LLMClient, catalog: Catalog, ir: ArchitectureIR) -> Critique:
    blocks, version = system(TASK)
    out = Critique(prompt_version=version)
    nodes = {n.id for n in ir.nodes}
    messages: list[dict[str, Any]] = [{"role": "user", "content": _context(ir, catalog)}]
    kept: list[dict[str, Any]] = []
    bad: list[tuple[dict[str, Any], list[str]]] = []
    for loop in range(MAX_LOOPS):
        found, turn = llm.structured(TASK, system=blocks, messages=messages, schema=SCHEMA)
        out.turns.append(turn)
        items = [i for i in found.get("findings", []) if isinstance(i, dict)][:MAX_FINDINGS]
        kept = [i for i in items if not _problems(i, nodes)]
        bad = [(i, p) for i in items if (p := _problems(i, nodes))]
        if not bad or loop == MAX_LOOPS - 1:
            break
        notes = "\n".join(f"- {i.get('title', '')!r} {'; '.join(p)}" for i, p in bad)
        messages += [
            {"role": "assistant", "content": json.dumps(found)},
            {
                "role": "user",
                "content": "Automated check: these findings were rejected.\n"
                f"{notes}\nReturn the full list again with them corrected or removed.",
            },
        ]
    out.dropped = len(bad)
    out.findings = [
        CriticFinding(
            title=str(i["title"])[:200],
            detail=str(i["detail"])[:1000],
            lens=str(i["lens"]),
            severity=str(i["severity"]),
            node_ids=[str(n) for n in i.get("node_ids", [])],
        )
        for i in kept
    ]
    return out
