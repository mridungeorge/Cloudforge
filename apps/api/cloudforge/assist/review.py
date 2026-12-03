"""deep_review: an agent with read-only tools that writes an in-depth review on request (FR-21).

It may call the engine and catalog tools only; an attempt to call a design tool is refused with an
error result. Every figure in the review must appear in a tool result or the design. A review that
fails the check is written once more; if it still fails, the unsupported figures are returned so
the page can mark them.
"""

import copy
import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from cloudforge.agent.context import design_summary
from cloudforge.agent.guard import NumberGuard
from cloudforge.agent.tools import Workspace, tool_definitions
from cloudforge.assist import data, system
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.llm.client import LLMClient, LLMError, Turn
from cloudforge.llm.config import TaskName

TASK: TaskName = "deep_review"
READ_ONLY = ("engine_", "catalog_")


@dataclass
class DeepReview:
    text: str = ""
    unsupported: list[str] = field(default_factory=list)
    stopped: str | None = None  # tool_rounds, budget or an LLMError code
    turns: list[Turn] = field(default_factory=list)
    cost_usd: Decimal = Decimal(0)
    prompt_version: str = ""


def read_only_tools() -> list[dict[str, Any]]:
    tools = [t for t in tool_definitions() if t["name"].startswith(READ_ONLY)]
    tools[-1] = {**tools[-1], "cache_control": {"type": "ephemeral"}}
    return tools


def deep_review(llm: LLMClient, catalog: Catalog, ir: ArchitectureIR) -> DeepReview:
    blocks, version = system(TASK)
    out = DeepReview(prompt_version=version)
    settings = llm.config.tasks[TASK]
    limit = llm.config.budgets.per_review_usd
    tools = read_only_tools()
    allowed = {t["name"] for t in tools}
    space = Workspace(copy.deepcopy(ir), catalog)
    design = design_summary(ir)
    guard = NumberGuard()
    guard.allow(design)
    messages: list[dict[str, Any]] = [
        {"role": "user", "content": data("design", design) + "\nWrite the review."}
    ]
    rounds, retried = 0, False
    while True:
        try:
            turn = llm.turn(
                TASK, system=blocks, tools=tools, messages=messages, on_text=lambda _: None
            )
        except LLMError as error:
            out.cost_usd += error.cost_usd
            out.stopped = error.code
            return out
        out.turns.append(turn)
        out.cost_usd += turn.cost_usd
        messages.append({"role": "assistant", "content": turn.content})
        if turn.stop_reason == "tool_use":
            rounds += 1
            results = []
            for block in turn.content:
                if getattr(block, "type", "") != "tool_use":
                    continue
                if block.name in allowed:
                    outcome = space.run(block.name, block.input)
                    content, is_error = outcome.content, outcome.is_error
                else:
                    content = json.dumps(
                        {"error": f"{block.name} is not available in a review; it is read-only"}
                    )
                    is_error = True
                guard.allow(content)
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": content,
                        "is_error": is_error,
                    }
                )
            messages.append({"role": "user", "content": results})
            if out.cost_usd >= limit:
                out.stopped = "budget"
                return out
            if rounds >= settings.max_tool_rounds:
                out.stopped = "tool_rounds"
                return out
            continue
        text = "".join(b.text for b in turn.content if getattr(b, "type", "") == "text").strip()
        out.text, out.unsupported = text, guard.unsupported(text)
        if not out.unsupported or retried or out.cost_usd >= limit:
            return out
        retried = True
        messages.append(
            {
                "role": "user",
                "content": f"Automated check: the review quoted {', '.join(out.unsupported)}, "
                "which no tool returned. Write the whole review again using only figures from "
                "tool results, or no figures.",
            }
        )
