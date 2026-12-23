"""Suggestions for an AI design: what to change, why, and what it costs (Decision 259).

The AI half of ``cloudforge/suggest.py``. A *change* edits parts and a *fix* is what a review
finding offers; both are made on a copy of the design and measured by the AI engines. An *idea* is
a practice from the principles library that fits this design; it has no figures, and says so. No
model takes part, and nothing here says answers will improve: only the evals can show that.
"""

from collections.abc import Callable, Iterator, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel

from cloudforge.ai.catalog import AiCatalog
from cloudforge.ai.graph import Design
from cloudforge.ai.lenses import load_lens
from cloudforge.ai.library import load_ai_library
from cloudforge.ai.models import AiIR, AiNode, Carries, Lens
from cloudforge.ai.ops import AiOpList, apply_ai_ops
from cloudforge.ai.priorities import change_ops
from cloudforge.ai.review import AiFinding, evaluate
from cloudforge.ai.rules import ORCHESTRATORS, add, connect, update
from cloudforge.catalog.loader import CatalogError
from cloudforge.ir.ops import OpError
from cloudforge.library import Link
from cloudforge.suggest import ChangeText, Figures, _Model
from cloudforge.suggest import difference as cloud_difference

Ops = list[dict[str, Any]]
MAX_MEASURED = 24  # each one evaluates the whole design again
_SMALLER = {"strongest": "balanced", "balanced": "fast"}


class IdeaRef(_Model):
    entry: str
    when: str


class AiAdviceFile(_Model):
    checked: str
    changes: dict[str, ChangeText]
    ideas: list[IdeaRef]


class AiFigures(Figures):
    unpriced: int
    """Lines with no published price. ``monthly`` leaves them out, so a rise here is a cost too."""


class AiSuggestion(BaseModel):
    id: str
    kind: Literal["change", "fix"]
    node_id: str | None
    title: str
    benefits: list[str]
    trade_offs: list[str]
    after: AiFigures
    ops: Ops


class AiIdea(BaseModel):
    entry: str
    title: str
    problem: str
    in_practice: str
    avoid_when: str
    impact: str
    links: list[Link]
    ops: Ops
    """The setting changes that apply it, or none when it is work outside the diagram."""


class AiSuggestions(BaseModel):
    currency: str = "USD"
    now: AiFigures
    note: str | None
    suggestions: list[AiSuggestion]
    ideas: list[AiIdea]


# -- changes -------------------------------------------------------------------------------------


def carries_for(source: str, target: str) -> Carries:
    """What a new connection between two kinds carries, as the canvas decides it."""
    if source == "eval_suite":
        return "evaluates"
    if target == "tracing":
        return "traces"
    if target in ("tool", "mcp_server", "code_sandbox"):
        return "tool_call"
    if source in ("document_source", "ingestion_pipeline"):
        return "documents"
    if target in ("retriever", "memory_store", "reranker"):
        return "context"
    if target in ("speech_to_text", "text_to_speech"):
        return "audio"
    return "request"


def free_id(ir: AiIR, prefix: str) -> str:
    taken, n = {node.id for node in ir.nodes}, 1
    while f"{prefix}_{n}" in taken:
        n += 1
    return f"{prefix}_{n}"


def replace_node(
    ir: AiIR, node: AiNode, kind: str, props: dict[str, Any], usage: dict[str, Any]
) -> Ops:
    """The same node with another kind: its id, name and connections stay."""
    edges = [e for e in ir.edges if node.id in (e.from_, e.to)]
    return [
        {"op": "remove_node", "id": node.id},
        add(node.id, kind, node.name, **props) | {"usage": usage},
        *({"op": "connect", **e.model_dump(by_alias=True, exclude_none=True)} for e in edges),
    ]


Made = Iterator[tuple[AiNode, Ops]]


def _add_keyword_search(design: Design) -> Made:
    ir = design.ir
    for node in design.of("retriever"):
        found = design.callees(node.id)
        vectors = [n for n in found if n.kind == "vector_index"]
        if not vectors or any(n.kind == "keyword_index" for n in found):
            continue
        new = free_id(ir, "keyword_index")
        ops: Ops = [add(new, "keyword_index", "Keyword index"), connect(node.id, new)]
        for edge in ir.edges:  # whatever fills the vector index fills this one too
            source = design.nodes.get(edge.from_)
            if source and source.kind == "ingestion_pipeline" and edge.to == vectors[0].id:
                ops.append(connect(source.id, new, edge.carries))
        yield node, ops


def _add_reranker(design: Design) -> Made:
    for node in design.of("retriever"):
        if not any(n.kind == "reranker" for n in design.callees(node.id)):
            new = free_id(design.ir, "reranker")
            yield node, [add(new, "reranker", "Reranker"), connect(node.id, new)]


def _add_fallback(design: Design) -> Made:
    waited = design.on_request_path()
    for node in design.of("chat_model"):
        if (
            node.id not in waited
            or design.is_fallback(node.id)
            or design.fallback_of(node.id)
            or design.props(node.id)["batch"]
        ):
            continue
        new = free_id(design.ir, "fallback_model")
        usage = design.usage(node.id) | {"request_share": 0}
        made = add(new, "chat_model", f"{node.name} fallback"[:200],
                   **{**design.props(node.id), "independent_endpoint": True})  # fmt: skip
        yield node, [made | {"usage": usage}, connect(node.id, new, "fallback")]


def _add_gateway(design: Design) -> Made:
    ir = design.ir
    models = [n for n in design.of("chat_model") if not design.is_fallback(n.id)]
    if len(models) < 2 or design.has("ai_gateway"):
        return
    new = free_id(ir, "ai_gateway")
    ops: Ops = [add(new, "ai_gateway", "AI gateway")]
    joined: set[str] = set()
    wanted = {m.id for m in models}
    for edge in ir.edges:
        caller = design.nodes.get(edge.from_)
        if edge.to not in wanted or caller is None or caller.kind not in ORCHESTRATORS:
            continue
        ops.append({"op": "disconnect", "from": edge.from_, "to": edge.to})
        for source, target in ((edge.from_, new), (new, edge.to)):
            if f"{source}>{target}" not in joined:
                joined.add(f"{source}>{target}")
                ops.append(connect(source, target))
    if joined:
        yield models[0], ops


def _agent_to_workflow(design: Design) -> Made:
    """Only a loop with no tools to choose between, in a design that only answers (rule QU05)."""
    if design.ir.requirements.autonomy != "answer_only":
        return
    workflow = design.catalog.kinds["workflow"]
    for node in design.of("agent_loop"):
        if any(n.kind in ("tool", "mcp_server") for n in design.callees(node.id)):
            continue
        props = {k: v for k, v in node.props.items() if k in workflow.props}
        usage = {k: v for k, v in node.usage.items() if k in workflow.usage}
        yield node, replace_node(design.ir, node, "workflow", props, usage)


def _smaller_model(design: Design) -> Made:
    for node in design.of("chat_model"):
        smaller = _SMALLER.get(design.props(node.id)["tier"])
        if smaller and not design.is_fallback(node.id):
            yield node, update(node.id, tier=smaller)


CHANGES: dict[str, Callable[[Design], Made]] = {
    "add_keyword_search": _add_keyword_search,
    "add_reranker": _add_reranker,
    "add_fallback": _add_fallback,
    "add_gateway": _add_gateway,
    "agent_to_workflow": _agent_to_workflow,
    "smaller_model": _smaller_model,
}


# -- ideas ---------------------------------------------------------------------------------------


def _conditions(design: Design) -> dict[str, bool]:
    need = design.ir.requirements
    tools = design.of("tool", "mcp_server")
    acts = any(design.props(t.id)["effect"] == "action" for t in tools)
    untrusted = bool(need.untrusted_input) or any(
        design.props(t.id)["returns_untrusted_content"] for t in tools
    )
    tiers = {design.props(m.id)["tier"] for m in design.of("chat_model")}
    return {
        "retrieval": design.has("retriever"),
        "ingestion": design.has("ingestion_pipeline"),
        "retrieval_with_evals": design.has("retriever") and design.has("eval_suite"),
        "code_reads_answer": bool(tiers) and need.use_case in ("extraction", "classification"),
        "model": bool(tiers),
        "conversation_without_memory": bool(tiers)
        and need.interaction in ("chat", "voice")
        and not design.has("memory_store"),
        "no_small_model": bool(tiers) and "fast" not in tiers,
        "untrusted_text_and_tools": untrusted and bool(tools),
        "actions": acts,
        "many_tools": len(tools) >= 5,
        "unchecked_answers": bool(tiers) and not design.has("output_guardrail"),
    }


@lru_cache
def _advice(root: Path) -> AiAdviceFile:
    text = (root / "advice" / "suggestions.yaml").read_text(encoding="utf-8")
    return AiAdviceFile.model_validate(yaml.safe_load(text))


def load_ai_advice(catalog: AiCatalog) -> AiAdviceFile:
    file = _advice(catalog.root)
    if set(file.changes) != set(CHANGES):
        raise CatalogError(f"AI advice: changes differ: {sorted(set(file.changes) ^ set(CHANGES))}")
    known = load_ai_library(catalog)
    if unknown := {i.entry for i in file.ideas} - known.keys():
        raise CatalogError(f"AI advice: no library entry {sorted(unknown)}")
    return file


def _ideas(design: Design) -> list[AiIdea]:
    holds = _conditions(design)
    library = load_ai_library(design.catalog)
    ideas = []
    for ref in load_ai_advice(design.catalog).ideas:
        if not holds[ref.when]:
            continue
        entry = library[ref.entry]
        ops: Ops = []
        if entry.applies:
            ops, _, _ = change_ops(
                design.ir, design.catalog, [(entry.title, entry.applies.changes)]
            )
            present = {n.kind for n in design.ir.nodes}
            if not ops and any(c.kind in present for c in entry.applies.changes):
                continue  # the design already does this
        ideas.append(
            AiIdea(
                entry=entry.id,
                title=entry.title,
                problem=entry.problem,
                in_practice=entry.in_practice,
                avoid_when=entry.avoid_when,
                impact=entry.impact.note,
                links=entry.links,
                ops=ops,
            )
        )
    return ideas


# -- together ------------------------------------------------------------------------------------


def measure(ir: AiIR, catalog: AiCatalog, lens: Lens) -> tuple[AiFigures, list[AiFinding]]:
    """The engines' figures for one design, and its findings."""
    found = evaluate(Design(ir, catalog), load_lens(catalog, lens))
    priced = any(line.monthly_usd is not None for line in found.cost.lines)
    known = ir.requirements.requests_per_day is not None and priced
    figures = AiFigures(
        monthly=found.cost.monthly_usd if known else None,
        complete=found.cost.complete,
        availability_pct=found.availability.composite_pct,
        high=found.review.high,
        medium=found.review.medium,
        low=found.review.low,
        unpriced=len(found.cost.unpriced),
    )
    return figures, found.review.findings


def apply(ir: AiIR, ops: Sequence[dict[str, Any]], catalog: AiCatalog) -> AiIR:
    return apply_ai_ops(ir, AiOpList.validate_python(ops), catalog)


def cost_note(ir: AiIR, now: AiFigures) -> str | None:
    """Why the cost is not the whole cost, in words a person can act on."""
    if ir.nodes and ir.requirements.requests_per_day is None:
        return "Set the requests per day to see what each change costs."
    if now.unpriced:
        return "Parts without a published price are left out of every cost shown here."
    return None


def suggest(ir: AiIR, catalog: AiCatalog, lens: Lens) -> AiSuggestions:
    now, findings = measure(ir, catalog, lens)
    design = Design(ir, catalog)
    advice = load_ai_advice(catalog).changes
    wanted: list[tuple[str, Literal["change", "fix"], str | None, ChangeText, Ops]] = []
    for finding in findings:
        if finding.fix:
            text = ChangeText(title=finding.title, benefits=[finding.detail], trade_offs=[])
            key = f"fix-{finding.rule_id}-{finding.node_id or 'design'}"
            wanted.append((key, "fix", finding.node_id, text, finding.fix))
    for name, make in CHANGES.items():
        found = list(make(design))
        others = 0
        if name == "add_fallback" and found:  # the same advice for every model: say it once
            others = len(found) - 1
            found = [max(found, key=lambda m: design.usage(m[0].id)["request_share"])]
        for node, ops in found:
            title = advice[name].title.format(name=node.name)
            trade_offs = list(advice[name].trade_offs)
            if others:
                count = "One other model has" if others == 1 else f"{others} other models have"
                trade_offs.append(f"{count} no fallback either.")
            text = advice[name].model_copy(update={"title": title, "trade_offs": trade_offs})
            wanted.append((f"{name}-{node.id}", "change", node.id, text, ops))

    suggestions: list[AiSuggestion] = []
    made: set[str] = set()
    for key, kind, node_id, text, ops in wanted[:MAX_MEASURED]:
        try:
            changed = apply(ir, ops, catalog)
        except OpError:  # this design would not accept it, so it is not advice
            continue
        result = changed.model_dump_json()
        if result in made:  # a finding already offers exactly this change
            continue
        made.add(result)
        suggestions.append(
            AiSuggestion(id=key, kind=kind, node_id=node_id, title=text.title,
                         benefits=text.benefits, trade_offs=text.trade_offs,
                         after=measure(changed, catalog, lens)[0], ops=ops)
        )  # fmt: skip
    # Fewer serious findings first. A smaller model comes last: its saving is certain and its
    # effect on the answers is not.
    suggestions.sort(
        key=lambda s: (
            s.id.startswith("smaller_model"),
            s.after.high - now.high,
            s.after.medium - now.medium,
            s.after.low - now.low,
            (s.after.monthly or 0) - (now.monthly or 0),
        )
    )
    return AiSuggestions(
        now=now, note=cost_note(ir, now), suggestions=suggestions, ideas=_ideas(design)
    )


def difference(before: AiFigures, after: AiFigures) -> dict[str, Any]:
    """What changed, already worked out: a model may quote these but not do the sum itself."""
    found = cloud_difference(before, after, "USD")
    if before.monthly is None or after.monthly is None:
        found["cost"] = "not known: no requests per day is set, or no part has a published price"
    if extra := after.unpriced - before.unpriced:
        word = "more" if extra > 0 else "fewer"
        found["not_in_the_cost"] = f"{abs(extra)} {word} with no published price"
    return found
