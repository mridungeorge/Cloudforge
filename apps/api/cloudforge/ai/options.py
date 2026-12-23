"""The same AI design taken in different directions, side by side (Decision 259).

Each option applies the settings, suggested changes and review fixes that serve one aim, and is
measured by the engines. The design's own ranking is kept, so
the findings in every column are judged by the same rules.
"""

from dataclasses import dataclass

from pydantic import BaseModel

from cloudforge.ai import priorities
from cloudforge.ai.catalog import AiCatalog
from cloudforge.ai.graph import Design
from cloudforge.ai.models import AiIR, AiPriority, Lens
from cloudforge.ai.suggest import CHANGES, AiFigures, Ops, apply, cost_note, measure
from cloudforge.ir.ops import OpError


@dataclass(frozen=True)
class _Direction:
    id: str
    title: str
    aim: str
    profile: AiPriority | None
    """Whose settings it applies."""
    fixes: frozenset[str]
    """The review lenses whose fixes it takes."""
    makes: tuple[str, ...]
    """The suggested changes it makes."""
    left: str
    """What is still the reader's to do."""


_DIRECTIONS = (
    _Direction(
        "cost_first", "Lowest cost", "Smaller models and no waste", "cost_first",
        frozenset({"cost"}), ("smaller_model",),
        "Smaller models may answer worse. Run your evals on both before you switch.",
    ),
    _Direction(
        "quality_first", "Best grounded answers", "Better evidence in front of the model",
        "quality_first", frozenset({"quality"}), ("add_keyword_search", "add_reranker"),
        "Only your evals can show that answers improved.",
    ),
    _Direction(
        "safety_first", "Safest", "Checks on the way in, on the way out and before acting",
        "safety_first", frozenset({"safety", "privacy"}), (),
        "No setting makes a design safe. Write adversarial examples and run them.",
    ),
    _Direction(
        "stays_up", "Stays up through failures", "An answer when a model or its endpoint fails",
        None, frozenset({"reliability"}), ("add_fallback",),
        "Run each fallback at another provider or region, and run your evals on it too.",
    ),
)  # fmt: skip
_LINES = {
    "add_keyword_search": "{name}: also searches by keyword",
    "add_reranker": "{name}: passages are reranked",
    "add_fallback": "{name}: has a fallback model",
    "smaller_model": "{name}: a smaller model",
}


class AiOption(BaseModel):
    id: str
    title: str
    aim: str
    changes: list[str]
    not_covered: list[str]
    figures: AiFigures
    ops: Ops


class AiOptions(BaseModel):
    currency: str = "USD"
    budget: str | None
    availability_target_pct: float | None
    note: str | None
    now: AiFigures
    options: list[AiOption]


def _take(ir: AiIR, catalog: AiCatalog, lens: Lens, way: _Direction) -> tuple[AiIR, Ops, list[str]]:
    ops: Ops = []
    lines: list[str] = []
    if way.profile:
        profile = priorities.load_ai_profiles(catalog)[way.profile]
        ops, lines, _ = priorities.change_ops(ir, catalog, [(profile.title, profile.changes)])
    design = apply(ir, ops, catalog)

    def take(more: Ops, line: str) -> None:
        nonlocal design, ops
        try:
            design = apply(design, more, catalog)
        except OpError:
            return  # this design does not accept it
        ops = ops + more
        lines.append(line)

    for name in way.makes:
        for node, more in list(CHANGES[name](Design(design, catalog))):
            take(more, _LINES[name].format(name=node.name))
    tried: set[tuple[str, str | None]] = set()
    while True:  # one fix at a time, because a fix can answer or move another finding
        finding = next(
            (
                f
                for f in measure(design, catalog, lens)[1]
                if f.fix and f.lens in way.fixes and (f.rule_id, f.node_id) not in tried
            ),
            None,
        )
        if finding is None or finding.fix is None:
            break
        tried.add((finding.rule_id, finding.node_id))
        take(finding.fix, f"Fixes: {finding.title}")
    return design, ops, lines


def compare(ir: AiIR, catalog: AiCatalog, lens: Lens) -> AiOptions:
    now, _ = measure(ir, catalog, lens)
    options = []
    for way in _DIRECTIONS:
        design, ops, changes = _take(ir, catalog, lens, way)
        options.append(
            AiOption(
                id=way.id,
                title=way.title,
                aim=way.aim,
                changes=changes,
                not_covered=[way.left],
                figures=measure(design, catalog, lens)[0],
                ops=ops,
            )
        )
    need = ir.requirements
    return AiOptions(
        budget=None if need.budget_monthly_usd is None else str(need.budget_monthly_usd),
        availability_target_pct=need.availability_target_pct,
        note=cost_note(ir, now),
        now=now,
        options=options,
    )
