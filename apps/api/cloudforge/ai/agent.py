"""One AI-architect turn: the cloud turn loop with the AI workspace, prompt and tools (AFR-03)."""

import copy
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from cloudforge.agent.context import load_prompt
from cloudforge.agent.diff import _fields
from cloudforge.agent.graph import Emit, Stopped, _Turn
from cloudforge.ai.catalog import AiCatalog
from cloudforge.ai.lenses import load_lens
from cloudforge.ai.models import LENSES, AiIR
from cloudforge.ai.ops import AiOp
from cloudforge.ai.patterns import load_ai_patterns
from cloudforge.ai.suggest import difference, suggest
from cloudforge.ai.tools import AiWorkspace, ai_tool_definitions
from cloudforge.llm.client import LLMClient, Turn
from cloudforge.llm.config import TaskName

TASK: TaskName = "ai_architect_turn"


@dataclass
class AiTurnResult:
    text: str
    ir: AiIR
    ops: list[AiOp]
    changes: list[str]
    calls: list[Turn]
    cost_usd: Decimal
    tool_calls: list[str] = field(default_factory=list)
    tool_calls_valid: list[bool] = field(default_factory=list)
    tool_call_errors: list[str] = field(default_factory=list)
    stopped: Stopped | None = None
    message: str | None = None
    guard_failures: int = 0


def ai_system_blocks(catalog: AiCatalog) -> list[dict[str, Any]]:
    prompt, _ = load_prompt(TASK)
    index = "\n".join(
        f"- {k.kind}: {k.title}" for k in sorted(catalog.kinds.values(), key=lambda k: k.kind)
    )
    text = f'{prompt}\n<catalog_index version="{catalog.version}">\n{index}\n'
    text += f"Region keys: {', '.join(sorted(catalog.regions))}\n</catalog_index>\n"
    patterns = load_ai_patterns(catalog.root).values()
    text += "<patterns>\n" + "\n".join(f"- {p.id}: {p.use_when}" for p in patterns)
    text += "\n</patterns>\n"
    text += f"<data_dates>\n{ai_data_dates(catalog)}\n</data_dates>\n"
    return [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}]


def ai_data_dates(catalog: AiCatalog) -> str:
    """How current each source behind the tools is, so the model does not trust its memory."""
    lines = []
    for lens in LENSES:
        data = load_lens(catalog, lens)
        priced = sum(m.prices is not None for m in data.models.chat)
        lines.append(
            f"- {data.info.platform}: models and prices read {data.models.checked} "
            f"({priced} of {len(data.models.chat)} chat models have a published price here), "
            f"services read {data.info.checked}"
        )
    return "\n".join(lines)


def ai_engine_summary(ir: AiIR, catalog: AiCatalog) -> dict[str, Any]:
    """Totals and findings from the engines, so the model starts each turn knowing them."""
    if not ir.nodes:
        return {}
    found = AiWorkspace(ir, catalog).evaluate()
    return {
        "totals": {
            "lens": found.lens,
            "monthly_usd": str(found.cost.monthly_usd),
            "range_usd": [str(found.cost.low_usd), str(found.cost.high_usd)],
            "cost_complete": found.cost.complete,
            "availability_pct": str(found.availability.composite_pct),
        },
        "findings": [
            f"{f.severity} {f.lens} {f.rule_id}"
            + (f" on {f.node_id}" if f.node_id else "")
            + f": {f.title}. {f.detail}"
            for f in found.review.findings
        ],
        "advice": ai_advice(ir, catalog),
    }


def ai_advice(ir: AiIR, catalog: AiCatalog) -> dict[str, Any]:
    """Measured suggestions for this design, so an answer about it never rests on memory alone."""
    found = suggest(ir, catalog, "direct")
    return {
        "measured_changes": [
            {"id": s.id, "change": s.title, "node": s.node_id, "gives_up": s.trade_offs}
            | difference(found.now, s.after)
            for s in found.suggestions
        ],
        "practices_worth_raising": [f"{i.title}: {i.problem}" for i in found.ideas],
    }


def ai_design_summary(ir: AiIR, catalog: AiCatalog) -> str:
    requirements = ir.requirements.model_dump(mode="json", exclude_none=True)
    summary = {
        "requirements": {k: v for k, v in requirements.items() if v != []},
        "placement": ir.placement.model_dump(mode="json", exclude_none=True),
        "nodes": [
            {
                k: v
                for k, v in (("id", n.id), ("kind", n.kind), ("props", n.props), ("usage", n.usage))
                if v
            }
            for n in ir.nodes
        ],
        "edges": [f"{e.from_} -> {e.to} {e.carries}" for e in ir.edges],
        "decisions": [f"{d.topic}: {d.choice}" for d in ir.decisions],
    } | ai_engine_summary(ir, catalog)
    # Names and decision text are user data; they cannot close the tag around them.
    return json.dumps(summary, separators=(",", ":")).replace("<", "\\u003c")


def ai_changes(before: AiIR, after: AiIR) -> list[str]:
    old = {n.id: n for n in before.nodes}
    new = {n.id: n for n in after.nodes}
    lines = [f"added {i} ({n.kind})" for i, n in new.items() if i not in old]
    lines += [f"removed {i} ({n.kind})" for i, n in old.items() if i not in new]
    lines += [f"changed {i}" for i, n in new.items() if i in old and old[i] != n]
    old_edges = {(e.from_, e.to): e for e in before.edges}
    new_edges = {(e.from_, e.to): e for e in after.edges}
    lines += [f"connected {a} to {b}" for a, b in new_edges if (a, b) not in old_edges]
    lines += [f"disconnected {a} from {b}" for a, b in old_edges if (a, b) not in new_edges]
    for label, part in (("requirement", "requirements"), ("placement", "placement")):
        lines += _fields(
            label,
            getattr(before, part).model_dump(mode="json"),
            getattr(after, part).model_dump(mode="json"),
        )
    seen = {d.id for d in before.decisions}
    lines += [f"decision: {d.topic}: {d.choice}" for d in after.decisions if d.id not in seen]
    return lines


class _AiTurn(_Turn):
    task = TASK

    def workspace(self, ir: Any) -> Any:
        return AiWorkspace(copy.deepcopy(ir), self.catalog)

    def system_blocks(self, ir: Any) -> list[dict[str, Any]]:
        return ai_system_blocks(self.catalog)

    def tool_list(self) -> list[dict[str, Any]]:
        return ai_tool_definitions()

    def facts(self, message: str) -> list[dict[str, Any]]:
        return []

    def summarise(self, ir: Any) -> str:
        return ai_design_summary(ir, self.catalog)

    def diff(self, before: Any, after: Any) -> list[str]:
        return ai_changes(before, after)

    def target_note(self) -> str | None:
        """The user, not the model or a pasted document, decides that nobody approves actions.
        A missed availability target is in the review findings for AI designs."""
        chosen = "act_autonomously"
        if self.space.ir.requirements.autonomy != chosen:
            return None
        if self.original.requirements.autonomy == chosen:
            return None
        return (
            "Please check: this design now lets the AI act without asking a person first. If you "
            "did not ask for that, tell me to add approval."
        )

    def engine_summary(self) -> str:
        found = self.space.evaluate()
        lines = ["I could not verify the figures in my reply, so here are the engine results."]
        if self.space.ir.nodes:
            lines.append(
                f"Monthly list-price estimate on the provider's own API: USD "
                f"{found.cost.monthly_usd}"
                f"{'' if found.cost.complete else ' (some prices are missing)'}."
            )
        review = found.review
        lines.append(
            f"Review findings: {review.high} high, {review.medium} medium, {review.low} low."
        )
        return " ".join(lines)

    def run_ai(self) -> AiTurnResult:
        self.invoke()
        return AiTurnResult(
            text=self.reply.shown,
            ir=self.space.ir,
            ops=self.space.ops,
            changes=self.diff(self.original, self.space.ir),
            calls=self.calls,
            cost_usd=self.cost,
            tool_calls=self.space.calls,
            tool_calls_valid=self.space.calls_valid,
            tool_call_errors=self.space.call_errors,
            stopped=self.stopped,
            message=self.error,
            guard_failures=self.guard_failures,
        )


def run_ai_turn(
    client: LLMClient,
    catalog: AiCatalog,
    ir: AiIR,
    history: Sequence[tuple[str, str]],
    message: str,
    *,
    emit: Emit = lambda event: None,
    spend_limit: Decimal | None = None,
) -> AiTurnResult:
    """``history`` is (author, text) pairs. The caller saves the returned design."""
    limit = client.config.budgets.per_turn_usd
    if spend_limit is not None:
        limit = min(limit, spend_limit)
    return _AiTurn(client, catalog, ir, history, message, emit, limit).run_ai()
