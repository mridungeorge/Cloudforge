"""Context budget per model: what is sent against what the model accepts (AFR-06)."""

from typing import Literal

from pydantic import BaseModel

from cloudforge.ai.graph import Design
from cloudforge.ai.lenses import LensData
from cloudforge.ai.models import AiNode

Status = Literal["ok", "over_window", "output_over_limit", "parts_exceed_input", "unknown"]


class Part(BaseModel):
    label: str
    tokens: int


class ContextBudget(BaseModel):
    node_id: str
    model: str | None
    window: int | None
    max_output: int | None
    input_tokens: int
    """The stated input per call."""
    output_tokens: int
    """The most the model may write, which the window must also hold."""
    parts: list[Part]
    largest: str | None
    headroom: int | None
    status: Status
    detail: str
    source_url: str | None = None


def _parts(design: Design, node: AiNode) -> list[Part]:
    props = design.props(node.id)
    parts = [
        Part(label="System prompt", tokens=props["system_prompt_tokens"]),
        Part(label="Tool definitions", tokens=props["tools_tokens"]),
    ]
    stated = {
        e.from_: e.tokens_per_request
        for e in design.ir.edges
        if e.to == node.id and e.tokens_per_request is not None
    }
    for caller in design.callers(node.id):
        if caller.id in stated:
            parts.append(Part(label=f"From {caller.name}", tokens=stated[caller.id]))
        # What the caller gathers before it calls the model is sent with the call.
        for sibling in design.callees(caller.id):
            if sibling.kind == "retriever":
                tokens = design.props(sibling.id)["context_tokens"]
                parts.append(Part(label=f"Retrieved by {sibling.name}", tokens=tokens))
            elif sibling.kind == "memory_store":
                tokens = design.props(sibling.id)["history_tokens"]
                parts.append(Part(label=f"History from {sibling.name}", tokens=tokens))
    return [p for p in parts if p.tokens]


def budgets(design: Design, lens: LensData) -> list[ContextBudget]:
    found = []
    for node in design.of("chat_model"):
        props, usage = design.props(node.id), design.usage(node.id)
        model = lens.chat_model(node, props)
        parts = _parts(design, node)
        named = sum(p.tokens for p in parts)
        stated = usage["input_tokens_per_call"]
        if stated > named:
            parts.append(Part(label="The request and conversation", tokens=stated - named))
        wanted = props["max_output_tokens"]
        status: Status
        if named > stated:
            status = "parts_exceed_input"
            detail = (
                f"The parts add up to {named:,} tokens, more than the {stated:,} input tokens "
                "stated for each call. Cost and latency use the stated figure, so they are low."
            )
        elif model is None:
            status, detail = "unknown", "No model is mapped for this tier on this platform."
        elif stated + wanted > model.context_window:
            status = "over_window"
            detail = (
                f"{stated:,} input plus {wanted:,} output tokens does not fit "
                f"{model.title}'s {model.context_window:,}-token window."
            )
        elif wanted > model.max_output:
            status = "output_over_limit"
            detail = f"{model.title} writes at most {model.max_output:,} tokens; {wanted:,} asked."
        else:
            status, detail = "ok", "Fits the model's window."
        found.append(
            ContextBudget(
                node_id=node.id,
                model=model.title if model else None,
                window=model.context_window if model else None,
                max_output=model.max_output if model else None,
                input_tokens=stated,
                output_tokens=wanted,
                parts=parts,
                largest=max(parts, key=lambda p: p.tokens).label if parts else None,
                headroom=model.context_window - stated - wanted if model else None,
                status=status,
                detail=detail,
                source_url=model.source_url if model else None,
            )
        )
    return found
