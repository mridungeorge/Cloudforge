"""The AI architect's tools: strict schemas and their server-side execution (AFR-03).

Same conventions as the cloud tools: every parameter is required, "no change" is an empty string
or list, and props travel as key/value strings typed against the kind's catalog entry.
"""

import re
from typing import Any

from jsonschema import Draft202012Validator

from cloudforge.agent.tools import (
    ToolError,
    ToolRunner,
    _object,
    _pairs,
    _text,
    _tool,
    _typed,
    _value,
)
from cloudforge.ai.catalog import AiCatalog
from cloudforge.ai.graph import Design
from cloudforge.ai.lenses import load_lens
from cloudforge.ai.models import LENSES, AiIR, Lens
from cloudforge.ai.ops import AiOp, AiOpList, apply_ai_ops
from cloudforge.ai.options import compare as compare_options
from cloudforge.ai.patterns import ai_pattern_ops, load_ai_patterns
from cloudforge.ai.review import AiEvaluation, evaluate
from cloudforge.ai.rules import add, connect, update
from cloudforge.ai.suggest import (
    carries_for,
    difference,
    free_id,
    measure,
    replace_node,
    suggest,
)

REQUIREMENT_KEYS = (
    "use_case (question_answering|assistant|extraction|classification|summarisation|coding|"
    "voice|research), interaction (chat|request|batch|voice|background), modalities (JSON list "
    "of text|image|document|audio), autonomy (answer_only|suggest|act_with_approval|"
    "act_autonomously), requests_per_day, peak_requests_per_second, corpus_documents, "
    "corpus_refresh (static|monthly|weekly|daily|hourly|live), latency_first_token_ms_p95, "
    "latency_total_ms_p95, quality_metric, quality_target (0 to 1), availability_target_pct, "
    "data_classification (public|internal|confidential|restricted), personal_data (true|false), "
    "untrusted_input (true|false), data_residency, compliance (JSON list of "
    "privacy_act_au|essential_eight|ism|iso_27001|soc_2|pci_dss), "
    "budget_monthly_usd (null when no budget is fixed), "
    "team_ai_maturity (solo|small_team|platform_team), priorities (JSON list of "
    "quality_first|safety_first|privacy_first|cost_first|latency_first|simplicity_first)"
)
CARRIES = ["request", "context", "tool_call", "documents", "audio", "fallback", "evaluates"]
_LENS = {"type": "string", "enum": list(LENSES)}


def ai_tool_definitions() -> list[dict[str, Any]]:
    """Fixed order and content: the whole list sits in the prompt cache."""
    lens = _object(lens=_LENS)
    return [
        _tool(
            "ir_set_requirements",
            "Record what the user needs. Use it as soon as an interview answer gives a "
            "requirement, before designing. Do not use it for hosting or region. Returns the "
            f"full requirements. Keys: {REQUIREMENT_KEYS}.",
            _object(patch=_pairs("Requirement keys to set; the value 'null' clears one.")),
        ),
        _tool(
            "ir_set_placement",
            "Set where the system runs. Use it for hosting (provider_api|cloud_platform|"
            "self_hosted), primary_region and fallback_region. Do not use it for requirements. "
            "Returns the full placement.",
            _object(patch=_pairs("Placement keys to set; the value 'null' clears one.")),
        ),
        _tool(
            "ir_add_node",
            "Add one component to the design. Use catalog_search first if unsure of the kind, "
            "its props or what it may call. Do not use it to change an existing component. "
            "Returns the new node id.",
            _object(
                id=_text("Short snake_case id, or an empty string to generate one."),
                kind=_text("A catalog kind."),
                name=_text("Display name, at most 200 characters."),
                props=_pairs("Props that differ from the catalog defaults."),
                usage=_pairs("Usage assumptions that differ from the catalog defaults."),
            ),
            [
                {
                    "id": "answer",
                    "kind": "chat_model",
                    "name": "Answer model",
                    "props": [{"key": "tier", "value": "balanced"}],
                    "usage": [{"key": "input_tokens_per_call", "value": "4500"}],
                }
            ],
        ),
        _tool(
            "ir_update_node",
            "Change an existing component. Use it for names, props and usage assumptions such "
            "as tokens per call. Do not use it to change a node's kind; remove and add instead. "
            "Returns the node after the change.",
            _object(
                id=_text("The node to change."),
                name=_text("New name, or an empty string to keep it."),
                props=_pairs("Props to change."),
                usage=_pairs("Usage assumptions to change."),
            ),
        ),
        _tool(
            "ir_remove_node",
            "Remove a component and every connection to it. Use it when a component is no "
            "longer needed. Returns the ids removed.",
            _object(id=_text("The node to remove.")),
        ),
        _tool(
            "ir_connect",
            "Join two components, from the caller to what it calls. Use 'user' as the source "
            "for the people or systems that call an entry point. A fallback edge joins a chat "
            "model to the model that backs it up; evaluates joins an eval suite to what it "
            "tests. Returns the two ends.",
            _object(
                source=_text("The calling node id, or 'user'."),
                target=_text("The node that is called."),
                carries={"type": "string", "enum": CARRIES},
            ),
        ),
        _tool(
            "ir_disconnect",
            "Remove the connection between two components. Returns the two ends.",
            _object(source=_text("The calling node id."), target=_text("The called node id.")),
        ),
        _tool(
            "ir_record_decision",
            "Record a significant choice and why, such as choosing an agent over a fixed "
            "workflow, or a default you assumed. Use choice 'open' for something the user "
            "still has to decide. Returns the decision id.",
            _object(
                topic=_text("What was decided, a few words."),
                choice=_text("What was chosen, or 'open'."),
                why=_text("The reason, one or two sentences."),
                alternatives={"type": "array", "items": {"type": "string"}},
            ),
        ),
        _tool(
            "ir_apply_pattern",
            "Add a whole reference pattern in one step. Use it when a listed "
            "pattern fits the use case, then adjust nodes afterwards. Returns the ids added.",
            _object(
                pattern_id=_text("A pattern id from the list in <patterns>."),
                params=_pairs(
                    "Usually empty. Overrides as node_id.prop using the pattern's own node ids."
                ),
            ),
        ),
        _tool(
            "ir_apply_suggestion",
            "Make one of the changes engine_suggest lists, exactly as it was measured. Prefer it "
            "to building the same change yourself. Returns the ids added and removed.",
            _object(lens=_LENS, id=_text("The id of a change from engine_suggest.")),
        ),
        _tool(
            "engine_get_review",
            "Run the design review for one hosting option. Use it after every design change. "
            "Returns findings by severity; each says what to look at.",
            lens,
        ),
        _tool(
            "engine_get_cost",
            "Estimate the monthly model and service cost for one hosting option at list price. "
            "Use it after every design change and whenever cost is discussed. Lines without a "
            "published price are listed as unpriced, never guessed.",
            lens,
        ),
        _tool(
            "engine_get_latency",
            "Add up the stated time of each component on the request path and compare it with "
            "the latency targets. Use it when latency matters. A component with no stated time "
            "makes the total unknown; this tool never predicts speed.",
            _object(),
        ),
        _tool(
            "engine_get_context_budget",
            "Check that each model's prompt fits its context window and output limit for one "
            "hosting option. Use it after changing prompts, retrieval, memory or tools.",
            lens,
        ),
        _tool(
            "engine_get_availability",
            "Combine the published SLAs of the services on the request path for one hosting "
            "option and compare with the availability target. A service with no published SLA "
            "makes the result unknown.",
            lens,
        ),
        _tool(
            "engine_compare_lenses",
            "Compare cost, availability and findings for the same design on the provider's own "
            "API, AWS, Azure and Google Cloud. Use it when the user asks where to host.",
            _object(),
        ),
        _tool(
            "engine_suggest",
            "Get measured improvements for this design and practices worth a look. Use it when "
            "the user asks for suggestions, what is wrong or what is missing. It does not change "
            "anything. Returns each change with its gains, trade-offs and before and after "
            "figures.",
            lens,
        ),
        _tool(
            "engine_try_change",
            "Try one change on a copy and measure it. Use it for every 'why not', 'should I' and "
            "'what if' question about a part, before you answer. It does not change the design. "
            "Returns the figures before and after, or why the design refuses the change.",
            _object(
                lens=_LENS,
                action={"type": "string", "enum": ["add", "replace_kind", "set_props", "remove"]},
                id=_text("The node the question is about. For add, the node that would call it."),
                kind=_text("The new kind for add and replace_kind, otherwise an empty string."),
                props=_pairs("Props to try, or an empty list."),
            ),
            [
                {
                    "lens": "direct",
                    "action": "add",
                    "id": "search",
                    "kind": "reranker",
                    "props": [],
                }
            ],
        ),
        _tool(
            "engine_compare_options",
            "Compare this design with itself taken four ways: lowest cost, best grounded answers, "
            "safest and staying up through failures. Use it when the user wants choices. It does "
            "not change anything. Returns figures and changes for each.",
            lens,
        ),
        _tool(
            "catalog_search",
            "Search the AI catalog for component kinds and reference patterns. Use it before "
            "adding a kind you have not used this turn. Returns matching kinds with props, "
            "usage fields and allowed connections, and patterns with when to use them.",
            _object(query=_text("Words describing the need, such as 'search documents'.")),
        ),
    ]


_SCHEMAS = {t["name"]: Draft202012Validator(t["input_schema"]) for t in ai_tool_definitions()}


class AiWorkspace(ToolRunner):
    """The AI design as the agent sees it during one turn, with the operations it has made."""

    schemas = _SCHEMAS
    requirement_keys = REQUIREMENT_KEYS
    ir: AiIR

    def __init__(self, ir: AiIR, catalog: AiCatalog) -> None:
        super().__init__()
        self.ir = ir
        self.began_with = {n.id for n in ir.nodes}
        self.catalog = catalog
        self.ops: list[AiOp] = []

    def _apply(self, ops: list[AiOp]) -> None:
        self.ir = apply_ai_ops(self.ir, ops, self.catalog)
        self.ops += ops

    def _op(self, **op: Any) -> None:
        self._apply(AiOpList.validate_python([op]))

    def _kind(self, node_id: str) -> str:
        node = next((n for n in self.ir.nodes if n.id == node_id), None)
        if node is None:
            raise ToolError(f"there is no node '{node_id}'")
        return node.kind

    def _specs(self, kind: str, part: str) -> Any:
        entry = self.catalog.kinds.get(kind)
        return getattr(entry, part) if entry else {}

    # -- edits

    def _ir_set_requirements(self, given: dict[str, Any]) -> dict[str, Any]:
        patch = {p["key"]: _value(p["value"]) for p in given["patch"]}
        self._check_requirements(patch)
        self._op(op="set_requirements", patch=patch)
        return {"requirements": self.ir.requirements.model_dump(mode="json", exclude_none=True)}

    def _ir_set_placement(self, given: dict[str, Any]) -> dict[str, Any]:
        patch = {p["key"]: _value(p["value"]) for p in given["patch"]}
        self._op(op="set_placement", patch=patch)
        return {"placement": self.ir.placement.model_dump(mode="json", exclude_none=True)}

    def _ir_add_node(self, given: dict[str, Any]) -> dict[str, Any]:
        before = {n.id for n in self.ir.nodes}
        kind = given["kind"]
        self._op(
            op="add_node",
            id=given["id"] or None,
            kind=kind,
            name=given["name"],
            props=_typed(given["props"], self._specs(kind, "props")),
            usage=_typed(given["usage"], self._specs(kind, "usage")),
        )
        return {"added": next(n.id for n in self.ir.nodes if n.id not in before)}

    def _ir_update_node(self, given: dict[str, Any]) -> dict[str, Any]:
        node_id = given["id"]
        kind = self._kind(node_id)
        op: dict[str, Any] = {
            "op": "update_node",
            "id": node_id,
            "props": _typed(given["props"], self._specs(kind, "props")),
            "usage": _typed(given["usage"], self._specs(kind, "usage")),
        }
        if given["name"]:
            op["name"] = given["name"]
        self._op(**op)
        node = next(n for n in self.ir.nodes if n.id == node_id)
        return {"node": node.model_dump(mode="json", exclude={"overrides"}, exclude_none=True)}

    def _ir_remove_node(self, given: dict[str, Any]) -> dict[str, Any]:
        self._op(op="remove_node", id=given["id"])
        return {"removed": [given["id"]]}

    def _ir_connect(self, given: dict[str, Any]) -> dict[str, Any]:
        edge = {"from": given["source"], "to": given["target"], "carries": given["carries"]}
        self._op(op="connect", **edge)
        return {"connected": [given["source"], given["target"]]}

    def _ir_disconnect(self, given: dict[str, Any]) -> dict[str, Any]:
        self._op(**{"op": "disconnect", "from": given["source"], "to": given["target"]})
        return {"disconnected": [given["source"], given["target"]]}

    def _ir_record_decision(self, given: dict[str, Any]) -> dict[str, Any]:
        self._op(op="record_decision", **given)
        return {"decision": self.ir.decisions[-1].id}

    def _ir_apply_pattern(self, given: dict[str, Any]) -> dict[str, Any]:
        params = {p["key"]: _value(p["value"]) for p in given["params"]}
        self._check_empty()
        before = {n.id for n in self.ir.nodes}
        self._apply(ai_pattern_ops(self.ir, self.catalog, given["pattern_id"], params))
        return {"added": [n.id for n in self.ir.nodes if n.id not in before]}

    def _check_empty(self) -> None:
        """A pattern starts a design. A live model asked for one fallback once put a whole agent
        team over the user's design, so one that already has components refuses."""
        if self.began_with & {n.id for n in self.ir.nodes}:
            raise ToolError(
                "the design already has components, so do not add a pattern to it. Make the change "
                "asked for with ir_apply_suggestion, ir_add_node, ir_connect or ir_update_node. "
                "Only when the user asked to start again, remove the components first"
            )
        super()._check_empty()

    def _ir_apply_suggestion(self, given: dict[str, Any]) -> dict[str, Any]:
        offered = suggest(self.ir, self.catalog, given["lens"]).suggestions
        chosen = next((s for s in offered if s.id == given["id"]), None)
        if chosen is None:
            ids = ", ".join(s.id for s in offered) or "none"
            raise ToolError(f"there is no suggestion '{given['id']}'. On offer: {ids}")
        before = {n.id for n in self.ir.nodes}
        self._apply(AiOpList.validate_python(chosen.ops))
        after = {n.id for n in self.ir.nodes}
        return {
            "done": chosen.title,
            "added": sorted(after - before),
            "removed": sorted(before - after),
        }

    # -- engines (read only)

    def evaluate(self, lens: Lens = "direct") -> AiEvaluation:
        return evaluate(Design(self.ir, self.catalog), load_lens(self.catalog, lens))

    def _engine_get_review(self, given: dict[str, Any]) -> dict[str, Any]:
        review = self.evaluate(given["lens"]).review
        return {
            "lens": given["lens"],
            "high": review.high,
            "medium": review.medium,
            "low": review.low,
            "findings": [
                f.model_dump(include={"rule_id", "severity", "node_id", "title", "detail"})
                | {"has_fix": f.fix is not None}
                for f in review.findings[:25]
            ],
            "not_shown": max(0, len(review.findings) - 25),
        }

    def _engine_get_cost(self, given: dict[str, Any]) -> dict[str, Any]:
        cost = self.evaluate(given["lens"]).cost
        priced = sorted(
            (line for line in cost.lines if line.monthly_usd is not None),
            key=lambda line: line.monthly_usd or 0,
            reverse=True,
        )
        return {
            "lens": cost.lens,
            "currency": "USD",
            "label": cost.label,
            "monthly_usd": str(cost.monthly_usd),
            "range_usd": [str(cost.low_usd), str(cost.high_usd)],
            "per_1000_requests_usd": str(cost.per_1000_requests_usd)
            if cost.per_1000_requests_usd is not None
            else None,
            "complete": cost.complete,
            "unpriced": cost.unpriced,
            "largest_lines": [
                {"node": line.node_id, "label": line.label, "monthly_usd": str(line.monthly_usd)}
                for line in priced[:8]
            ],
        }

    def _engine_get_latency(self, given: dict[str, Any]) -> dict[str, Any]:
        result = self.evaluate().latency
        return {
            "paths": [
                p.model_dump(mode="json", exclude={"hops"})
                | {"hops": [f"{h.name}: {h.ms if h.ms is not None else 'unknown'}" for h in p.hops]}
                for p in result.paths
            ],
            "caveat": "Sums of stated figures only. Measure before promising a time.",
        }

    def _engine_get_context_budget(self, given: dict[str, Any]) -> dict[str, Any]:
        found = self.evaluate(given["lens"]).context
        return {"lens": given["lens"], "models": [b.model_dump(mode="json") for b in found]}

    def _engine_get_availability(self, given: dict[str, Any]) -> dict[str, Any]:
        result = self.evaluate(given["lens"]).availability
        return {
            "lens": result.lens,
            "composite_pct": result.composite_pct,
            "paths": [
                p.model_dump(mode="json", exclude={"components", "not_counted"})
                for p in result.paths
            ],
            "caveat": result.note,
        }

    def _engine_compare_lenses(self, given: dict[str, Any]) -> dict[str, Any]:
        compared: dict[str, Any] = {}
        for lens in LENSES:
            found = self.evaluate(lens)
            compared[lens] = {
                "monthly_usd": str(found.cost.monthly_usd),
                "cost_complete": found.cost.complete,
                "unpriced": len(found.cost.unpriced),
                "composite_pct": found.availability.composite_pct,
                "findings": {
                    "high": found.review.high,
                    "medium": found.review.medium,
                    "low": found.review.low,
                },
            }
        return compared

    # -- advice (read only): every figure is the engines', on a copy of the design

    def _engine_suggest(self, given: dict[str, Any]) -> dict[str, Any]:
        found = suggest(self.ir, self.catalog, given["lens"])
        return {
            "lens": given["lens"],
            "now": found.now.model_dump(mode="json"),
            "note": found.note,
            "changes": [
                s.model_dump(include={"id", "title", "node_id", "benefits", "trade_offs"})
                | difference(found.now, s.after)
                for s in found.suggestions
            ],
            "practices": [
                i.model_dump(include={"title", "problem", "in_practice", "avoid_when", "impact"})
                for i in found.ideas
            ],
            "practices_note": "Practices have no measured figures here. Say so.",
        }

    def _engine_try_change(self, given: dict[str, Any]) -> dict[str, Any]:
        node_id, action, kind = given["id"], given["action"], given["kind"]
        node = next((n for n in self.ir.nodes if n.id == node_id), None)
        if node is None:
            raise ToolError(f"there is no node '{node_id}'")
        entry = self.catalog.kinds.get(kind)
        if action in ("add", "replace_kind") and entry is None:
            raise ToolError(f"'{kind}' is not a catalog kind; use catalog_search")
        props = _typed(given["props"], self._specs(kind or node.kind, "props"))
        if action == "add":
            new = free_id(self.ir, kind)
            ops = [add(new, kind, kind.replace("_", " ").capitalize(), **props)]
            carries = carries_for(node.kind, kind)
            if node.kind == kind == "chat_model":
                carries = "fallback"
            ops.append(connect(node_id, new, carries))
        elif action == "replace_kind" and entry is not None:
            had_props = self.catalog.resolve_props(node.kind, node.props)
            had_usage = self.catalog.resolve_usage(node.kind, node.usage)
            kept = {k: v for k, v in had_props.items() if k in entry.props}
            usage = {k: v for k, v in had_usage.items() if k in entry.usage}
            ops = replace_node(self.ir, node, kind, kept | props, usage)
        elif action == "set_props":
            ops = update(node_id, **props)
        else:
            ops = [{"op": "remove_node", "id": node_id}]
        tried = apply_ai_ops(self.ir, AiOpList.validate_python(ops), self.catalog)
        before, old = measure(self.ir, self.catalog, given["lens"])
        after, new_findings = measure(tried, self.catalog, given["lens"])
        had, has = ({(f.rule_id, f.node_id): f for f in found} for found in (old, new_findings))

        def line(finding: Any) -> str:
            return f"{finding.severity}: {finding.title}. {finding.detail}"

        return difference(before, after) | {
            "problems_it_solves": [line(f) for k, f in had.items() if k not in has],
            "problems_it_causes": [line(f) for k, f in has.items() if k not in had],
            "note": "Tried on a copy; the design is unchanged. Answer quality is not measured: "
            "only the evals can show it. Say the cost difference as given.",
        }

    def _engine_compare_options(self, given: dict[str, Any]) -> dict[str, Any]:
        found = compare_options(self.ir, self.catalog, given["lens"])
        body = found.model_dump(mode="json")
        for option, made in zip(body["options"], found.options, strict=True):
            del option["ops"], option["figures"], option["id"]  # an id is not for the user
            option |= difference(found.now, made.figures)
        return body

    # -- catalog

    def _card(self, e: Any) -> dict[str, Any]:
        """What the model needs to know to place, set and connect one kind."""
        return {
            "kind": e.kind,
            "title": e.title,
            "summary": e.summary,
            "connects_to": e.connects_to,
            "accepts_user": e.accepts_user,
            "props": {
                k: s.model_dump(exclude_none=True, exclude={"type"}) for k, s in e.props.items()
            },
            "usage": list(e.usage),
        }

    def _catalog_search(self, given: dict[str, Any]) -> dict[str, Any]:
        words = [w for w in re.findall(r"[a-z0-9]+", given["query"].lower()) if len(w) > 2]

        def score(*texts: str) -> int:
            haystack = " ".join(texts).lower().replace("_", " ")
            return sum(w in haystack for w in words)

        kinds = []
        for entry in self.catalog.kinds.values():
            hits = 2 * score(entry.kind, entry.title) + score(
                entry.summary, entry.group, " ".join(entry.props)
            )
            if hits:
                kinds.append((hits, entry))
        kinds.sort(key=lambda item: (-item[0], item[1].kind))
        patterns = [
            (score(p.id, p.title, p.summary, p.use_when), p)
            for p in load_ai_patterns(self.catalog.root).values()
        ]
        patterns = sorted((p for p in patterns if p[0]), key=lambda item: (-item[0], item[1].id))
        result: dict[str, Any] = {
            "kinds": [self._card(e) for _, e in kinds[:6]],
            "patterns": [
                {
                    "id": p.id,
                    "summary": p.summary,
                    "use_when": p.use_when,
                    "avoid_when": p.avoid_when,
                    "nodes": [f"{n.id} ({n.kind})" for n in p.nodes],
                }
                for _, p in patterns[:3]
            ],
        }
        if not kinds and not patterns:
            result["note"] = "nothing matches; record it as an open decision"
        return result
