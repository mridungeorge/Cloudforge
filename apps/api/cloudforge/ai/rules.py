"""Conditions for the rules in packages/catalog/ai/rules/review.yaml.

Each yields (node_id, detail, fix_ops). ``fix_ops`` are AI design operations, or None when the
fix needs a human choice.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from cloudforge.ai.availability import AiAvailability
from cloudforge.ai.context import ContextBudget
from cloudforge.ai.cost import AiEstimate
from cloudforge.ai.graph import Design
from cloudforge.ai.latency import LatencyBudget
from cloudforge.ai.models import AiNode

Hit = tuple[str | None, str, list[dict[str, Any]] | None]
Rule = Callable[["Facts"], Iterator[Hit]]
RULES: dict[str, Rule] = {}

ORCHESTRATORS = ("workflow", "agent_loop")
ENTRIES = ("api_endpoint", "voice_gateway")
INDEXES = ("vector_index", "keyword_index")
# Kinds that stand beside a design rather than in its call graph.
_STANDALONE = ("tracing", "eval_suite")
_REFRESH = ["static", "monthly", "weekly", "daily", "hourly", "live"]
_SCHEDULE = ["once", "monthly", "weekly", "daily", "hourly", "live"]
CACHEABLE_PREFIX_TOKENS = 1024


@dataclass
class Facts:
    design: Design
    lens: str
    cost: AiEstimate
    contexts: list[ContextBudget]
    latency: LatencyBudget
    availability: AiAvailability

    @property
    def need(self) -> Any:
        return self.design.ir.requirements

    def each(self, *kinds: str) -> Iterator[tuple[AiNode, dict[str, Any]]]:
        for node in self.design.of(*kinds):
            yield node, self.design.props(node.id)

    def free_id(self, prefix: str) -> str:
        n = 1
        while f"{prefix}_{n}" in self.design.nodes:
            n += 1
        return f"{prefix}_{n}"

    def actions(self) -> list[AiNode]:
        """Tools and MCP servers that change something outside the system."""
        return [n for n, p in self.each("tool", "mcp_server") if p["effect"] == "action"]

    def takes_untrusted_text(self) -> bool:
        return bool(
            self.need.untrusted_input
            or any(p["public"] for _, p in self.each(*ENTRIES))
            or any(not p["trusted"] for _, p in self.each("document_source"))
            or any(p["returns_untrusted_content"] for _, p in self.each("tool", "mcp_server"))
        )

    def sensitive(self) -> bool:
        return self.need.data_classification in ("confidential", "restricted")


def rule(rule_id: str) -> Callable[[Rule], Rule]:
    def register(check: Rule) -> Rule:
        RULES[rule_id] = check
        return check

    return register


def update(node_id: str, **props: Any) -> list[dict[str, Any]]:
    return [{"op": "update_node", "id": node_id, "props": props}]


def add(node_id: str, kind: str, name: str, **props: Any) -> dict[str, Any]:
    return {"op": "add_node", "id": node_id, "kind": kind, "name": name, "props": props}


def connect(source: str, target: str, carries: str = "request") -> dict[str, Any]:
    return {"op": "connect", "from": source, "to": target, "carries": carries}


# -- Quality


@rule("QU01")
def no_evals(f: Facts) -> Iterator[Hit]:
    if f.design.ir.nodes and not f.design.has("eval_suite"):
        yield (
            None,
            "nothing measures whether answers are good",
            [add(f.free_id("eval_suite"), "eval_suite", "Evals")],
        )


@rule("QU02")
def evals_without_examples(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("eval_suite"):
        if p["dataset_source"] == "none" or p["cases"] == 0:
            yield node.id, f"{node.name} has no dataset source or no cases", None


@rule("QU03")
def evals_do_not_gate(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("eval_suite"):
        if not p["ci_gate"]:
            yield (
                node.id,
                f"{node.name} does not block a failing change",
                update(node.id, ci_gate=True),
            )


@rule("QU04")
def no_reranker(f: Facts) -> Iterator[Hit]:
    if (f.need.quality_target or 0) < 0.9:
        return
    for node, _ in f.each("retriever"):
        if not any(n.kind == "reranker" for n in f.design.callees(node.id)):
            new = f.free_id("reranker")
            fix = [add(new, "reranker", "Reranker"), connect(node.id, new)]
            yield node.id, f"{node.name} passes its first results straight to the model", fix


@rule("QU05")
def agent_where_workflow_fits(f: Facts) -> Iterator[Hit]:
    if f.need.autonomy != "answer_only" or f.actions():
        return
    for node, _ in f.each("agent_loop"):
        tools = [n for n in f.design.callees(node.id) if n.kind in ("tool", "mcp_server")]
        if not tools:
            yield node.id, f"{node.name} has no tools to choose between", None


@rule("QU06")
def no_feedback(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("tracing"):
        if not p["feedback_capture"]:
            yield (
                node.id,
                f"{node.name} does not record ratings or corrections",
                update(node.id, feedback_capture=True),
            )


@rule("QU07")
def retriever_without_index(f: Facts) -> Iterator[Hit]:
    for node, _ in f.each("retriever"):
        if not any(n.kind in INDEXES for n in f.design.callees(node.id)):
            yield node.id, f"{node.name} has nothing to search", None


@rule("QU08")
def no_citations(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("retriever"):
        if not p["citations"]:
            yield (
                node.id,
                f"{node.name} drops each passage's source",
                update(node.id, citations=True),
            )


@rule("QU09")
def threshold_below_target(f: Facts) -> Iterator[Hit]:
    target = f.need.quality_target
    for node, p in f.each("eval_suite"):
        if target is not None and p["threshold"] < target:
            detail = f"{node.name} passes at {p['threshold']} but the target is {target}"
            yield node.id, detail, update(node.id, threshold=target)


@rule("QU10")
def tuning_without_holdout(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("fine_tune_job"):
        if not p["holdout_eval"]:
            yield (
                node.id,
                f"{node.name} tests on what it trained on",
                update(node.id, holdout_eval=True),
            )


@rule("QU11")
def stale_index(f: Facts) -> Iterator[Hit]:
    wanted = f.need.corpus_refresh
    if wanted in (None, "static"):
        return
    for node, p in f.each("ingestion_pipeline"):
        if _SCHEDULE.index(p["schedule"]) < _REFRESH.index(wanted):
            detail = f"{node.name} runs {p['schedule']} but documents change {wanted}"
            yield node.id, detail, update(node.id, schedule=wanted)


@rule("QU12")
def evals_test_nothing(f: Facts) -> Iterator[Hit]:
    for node, _ in f.each("eval_suite"):
        if not f.design.callees(node.id, frozenset({"evaluates"})):
            yield node.id, f"{node.name} does not say what it tests", None


# -- Safety


def _injection_checked(f: Facts) -> bool:
    return any(p["injection_check"] for _, p in f.each("input_guardrail"))


@rule("SA01")
def untrusted_text_reaches_actions(f: Facts) -> Iterator[Hit]:
    if not f.actions() or not f.takes_untrusted_text() or _injection_checked(f):
        return
    off = [n for n, p in f.each("input_guardrail") if not p["injection_check"]]
    fix = update(off[0].id, injection_check=True) if off else None
    names = ", ".join(n.name for n in f.actions())
    yield None, f"nothing checks for injected instructions before {names} can be called", fix


@rule("SA02")
def action_without_approval(f: Facts) -> Iterator[Hit]:
    if f.need.autonomy == "act_autonomously":
        return
    for node in f.actions():
        if not any(n.kind == "human_approval" for n in f.design.callees(node.id)):
            new = f.free_id("human_approval")
            fix = [add(new, "human_approval", "Approval"), connect(node.id, new)]
            yield node.id, f"{node.name} changes something with nobody asked first", fix


@rule("SA03")
def acts_but_meant_to_answer(f: Facts) -> Iterator[Hit]:
    if f.need.autonomy == "answer_only":
        for node in f.actions():
            yield (
                node.id,
                f"{node.name} is an action, but autonomy is answer only",
                update(node.id, effect="read"),
            )


@rule("SA04")
def no_step_limit(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("agent_loop"):
        if p["max_steps"] == 0:
            yield node.id, f"{node.name} can loop without end", update(node.id, max_steps=12)


@rule("SA05")
def no_spend_limit(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("agent_loop"):
        if p["max_spend_usd_per_run"] == 0:
            yield (
                node.id,
                f"{node.name} has no spend limit for one run",
                update(node.id, max_spend_usd_per_run=1),
            )


def _guard_entry(f: Facts, entry: AiNode) -> list[dict[str, Any]] | None:
    """Put an input guardrail between an entry and what it calls, where the catalog allows."""
    allowed = set(f.design.catalog.kinds["input_guardrail"].connects_to)
    callees = f.design.callees(entry.id)
    if not callees or any(n.kind not in allowed for n in callees):
        return None
    new = f.free_id("input_guardrail")
    ops = [add(new, "input_guardrail", "Input checks"), connect(entry.id, new)]
    for callee in callees:
        ops.append({"op": "disconnect", "from": entry.id, "to": callee.id})
        ops.append(connect(new, callee.id))
    return ops


@rule("SA06")
def public_entry_unguarded(f: Facts) -> Iterator[Hit]:
    for node, p in f.each(*ENTRIES):
        guarded = any(n.kind == "input_guardrail" for n in f.design.reachable(node.id))
        if p["public"] and not guarded:
            yield (
                node.id,
                f"{node.name} passes what outsiders send straight on",
                _guard_entry(f, node),
            )


@rule("SA07")
def coding_without_sandbox(f: Facts) -> Iterator[Hit]:
    coding = f.need.use_case == "coding" and f.design.has("agent_loop")
    if coding and not f.design.has("code_sandbox"):
        yield None, "generated code would run where the agent runs", None


@rule("SA08")
def sandbox_with_network(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("code_sandbox"):
        if p["network"]:
            yield (
                node.id,
                f"{node.name} lets generated code call out",
                update(node.id, network=False),
            )


@rule("SA09")
def third_party_mcp_no_auth(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("mcp_server"):
        if p["third_party"] and p["auth"] == "none":
            yield (
                node.id,
                f"{node.name} is run by someone else and asks for no sign-in",
                update(node.id, auth="oauth"),
            )


@rule("SA10")
def public_answers_unchecked(f: Facts) -> Iterator[Hit]:
    if f.design.has("output_guardrail"):
        return
    for node, p in f.each(*ENTRIES):
        if not p["public"]:
            continue
        callers = [n for n in f.design.reachable(node.id) if n.kind in ORCHESTRATORS]
        fix = None
        if callers:
            new = f.free_id("output_guardrail")
            fix = [add(new, "output_guardrail", "Output checks"), connect(callers[0].id, new)]
        yield node.id, f"answers through {node.name} go out as the model wrote them", fix


@rule("SA11")
def no_adversarial_cases(f: Facts) -> Iterator[Hit]:
    if not f.takes_untrusted_text():
        return
    for node, p in f.each("eval_suite"):
        if p["adversarial_cases"] == 0:
            yield node.id, f"{node.name} never tries to break the system", None


@rule("SA12")
def unauthenticated_entry(f: Facts) -> Iterator[Hit]:
    for node, p in f.each(*ENTRIES):
        if not p["auth_required"]:
            yield node.id, f"{node.name} accepts anyone", update(node.id, auth_required=True)


@rule("SA13")
def loose_tool_schema(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("tool"):
        if not p["strict_schema"]:
            yield (
                node.id,
                f"{node.name} does not validate its arguments strictly",
                update(node.id, strict_schema=True),
            )


# -- Privacy


@rule("PR01")
def personal_data_unredacted(f: Facts) -> Iterator[Hit]:
    if not f.need.personal_data or not f.design.has("chat_model"):
        return
    guards = list(f.each("input_guardrail"))
    if any(p["pii_redaction"] for _, p in guards):
        return
    fix = update(guards[0][0].id, pii_redaction=True) if guards else None
    yield None, "requests hold personal data and nothing removes it before the model", fix


@rule("PR02")
def residency_on_provider_api(f: Facts) -> Iterator[Hit]:
    if f.need.data_residency and f.lens == "direct" and f.design.has("chat_model"):
        detail = (
            f"data must stay in {f.need.data_residency}; confirm where the provider's own "
            "API runs inference, or host on a cloud platform in that region"
        )
        yield None, detail, None


@rule("PR03")
def traces_hold_personal_data(f: Facts) -> Iterator[Hit]:
    if not f.need.personal_data:
        return
    for node, p in f.each("tracing"):
        if p["store_prompt_bodies"]:
            yield (
                node.id,
                f"{node.name} stores full prompts and replies",
                update(node.id, store_prompt_bodies=False),
            )


@rule("PR04")
def retrieval_ignores_reader(f: Facts) -> Iterator[Hit]:
    if not f.sensitive():
        return
    for node, p in f.each("retriever"):
        if not p["access_filter"]:
            yield (
                node.id,
                f"{node.name} can return passages the asker may not read",
                update(node.id, access_filter=True),
            )


@rule("PR05")
def long_memory(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("memory_store"):
        if p["scope"] == "user" and p["retention_days"] > 365:
            yield (
                node.id,
                f"{node.name} keeps {p['retention_days']} days",
                update(node.id, retention_days=365),
            )


@rule("PR06")
def tuning_on_customer_data(f: Facts) -> Iterator[Hit]:
    recorded = any("training data" in d.topic.lower() for d in f.design.ir.decisions)
    for node, p in f.each("fine_tune_job"):
        if p["uses_customer_data"] and not recorded:
            detail = f"{node.name} trains on customer data; record who agreed and on what basis"
            yield node.id, detail, None


@rule("PR07")
def third_party_sees_confidential(f: Facts) -> Iterator[Hit]:
    if f.sensitive():
        for node, p in f.each("mcp_server"):
            if p["third_party"]:
                yield node.id, f"{node.name} is outside your organisation", None


# -- Reliability


@rule("RL01")
def no_fallback(f: Facts) -> Iterator[Hit]:
    if (f.need.availability_target_pct or 0) < 99.9:
        return
    if any(p["fallback"] for _, p in f.each("ai_gateway")):
        return
    waited = f.design.on_request_path()
    for node, _ in f.each("chat_model"):
        alone = not f.design.is_fallback(node.id) and f.design.fallback_of(node.id) is None
        if node.id in waited and alone:
            yield node.id, f"an outage of {node.name}'s endpoint stops every answer", None


@rule("RL02")
def no_retry(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("chat_model"):
        if p["max_retries"] == 0:
            yield (
                node.id,
                f"{node.name} gives up on the first error",
                update(node.id, max_retries=2),
            )


@rule("RL03")
def prompt_does_not_fit(f: Facts) -> Iterator[Hit]:
    for budget in f.contexts:
        if budget.status in ("over_window", "output_over_limit"):
            yield budget.node_id, budget.detail, None


@rule("RL04")
def input_smaller_than_parts(f: Facts) -> Iterator[Hit]:
    for budget in f.contexts:
        if budget.status == "parts_exceed_input":
            total = sum(p.tokens for p in budget.parts)
            fix = [
                {
                    "op": "update_node",
                    "id": budget.node_id,
                    "usage": {"input_tokens_per_call": total},
                }
            ]
            yield budget.node_id, budget.detail, fix


@rule("RL05")
def latency_missed(f: Facts) -> Iterator[Hit]:
    for path in f.latency.paths:
        if path.meets_total is False:
            detail = f"{path.total_ms:,} ms in total against {path.total_target_ms:,} ms"
            yield path.entry, detail, None
        if path.meets_first_token is False:
            detail = (
                f"{path.first_token_ms:,} ms to the first token against "
                f"{path.first_token_target_ms:,} ms"
            )
            yield path.entry, detail, None


@rule("RL06")
def latency_unknown(f: Facts) -> Iterator[Hit]:
    wanted = f.need.latency_total_ms_p95 or f.need.latency_first_token_ms_p95
    for path in f.latency.paths:
        if wanted and path.unknown:
            names = ", ".join(path.unknown)
            yield path.entry, f"no time is stated for: {names}", None


@rule("RL07")
def sla_below_target(f: Facts) -> Iterator[Hit]:
    for path in f.availability.paths:
        if path.meets_target is False:
            detail = f"{path.composite_pct}% against {path.target_pct}%; weakest: {path.weakest}"
            yield path.entry, detail, None


@rule("RL08")
def sla_unknown(f: Facts) -> Iterator[Hit]:
    if f.need.availability_target_pct is None:
        return
    for path in f.availability.paths:
        if path.unknown:
            yield path.entry, f"no published figure for: {', '.join(path.unknown)}", None


@rule("RL09")
def long_run_cannot_resume(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("agent_loop"):
        if p["timeout_s"] > 600 and not p["checkpoints"]:
            yield (
                node.id,
                f"{node.name} may run {p['timeout_s']} s and starts again on failure",
                (update(node.id, checkpoints=True)),
            )


@rule("RL10")
def fallback_shares_endpoint(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("chat_model"):
        if f.design.is_fallback(node.id) and not p["independent_endpoint"]:
            yield node.id, f"{node.name} fails with the model it backs up", None


# -- Cost


@rule("CT01")
def over_budget(f: Facts) -> Iterator[Hit]:
    budget = f.need.budget_monthly_usd
    if budget is not None and f.cost.monthly_usd > budget:
        more = " so far" if not f.cost.complete else ""
        yield None, f"USD {f.cost.monthly_usd:,.2f} a month{more} against USD {budget:,.2f}", None


@rule("CT02")
def no_budget(f: Facts) -> Iterator[Hit]:
    if f.need.budget_monthly_usd is None and f.design.has("chat_model"):
        yield None, "nothing to compare the estimate with", None


@rule("CT03")
def incomplete_estimate(f: Facts) -> Iterator[Hit]:
    if f.cost.unpriced:
        yield None, f"no price for: {'; '.join(f.cost.unpriced)}", None


@rule("CT04")
def uncached_prefix(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("chat_model"):
        prefix = p["system_prompt_tokens"] + p["tools_tokens"]
        if prefix >= CACHEABLE_PREFIX_TOKENS and not p["prompt_caching"] and not p["batch"]:
            stated = f.design.usage(node.id)["input_tokens_per_call"]
            share = round(min(prefix / stated, 1), 2) if stated else 0
            fix = [
                {
                    "op": "update_node",
                    "id": node.id,
                    "props": {"prompt_caching": True},
                    "usage": {"cached_input_share": share},
                }
            ]
            yield node.id, f"{node.name} resends {prefix:,} fixed tokens at full price", fix


@rule("CT05")
def batch_at_live_rates(f: Facts) -> Iterator[Hit]:
    if f.need.interaction != "batch":
        return
    for node, p in f.each("chat_model"):
        if not p["batch"]:
            yield node.id, f"{node.name} answers nobody live", update(node.id, batch=True)


@rule("CT06")
def strongest_for_everything(f: Facts) -> Iterator[Hit]:
    tiers = [p["tier"] for n, p in f.each("chat_model") if not f.design.is_fallback(n.id)]
    if tiers and all(t == "strongest" for t in tiers):
        yield None, "no cheaper model handles the easy requests", None


@rule("CT07")
def gateway_without_spend_limit(f: Facts) -> Iterator[Hit]:
    budget = f.need.budget_monthly_usd
    for node, p in f.each("ai_gateway"):
        if budget is not None and p["spend_limit_usd_month"] == 0:
            yield (
                node.id,
                f"{node.name} would keep spending past the budget",
                update(node.id, spend_limit_usd_month=float(Decimal(budget))),
            )


# -- Operations


@rule("OP01")
def no_tracing(f: Facts) -> Iterator[Hit]:
    if f.design.has("chat_model") and not f.design.has("tracing"):
        yield (
            None,
            "a bad answer could not be traced to its cause",
            [add(f.free_id("tracing"), "tracing", "Tracing")],
        )


@rule("OP02")
def no_alerts(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("tracing"):
        if not p["alerts"]:
            yield (
                node.id,
                f"{node.name} is only looked at when someone remembers to",
                update(node.id, alerts=True),
            )


@rule("OP03")
def models_without_gateway(f: Facts) -> Iterator[Hit]:
    models = f.design.of("chat_model", "self_hosted_inference")
    if len(models) >= 3 and not f.design.has("ai_gateway"):
        yield None, f"{len(models)} models each hold their own keys, limits and retries", None


@rule("OP04")
def cost_not_tracked(f: Facts) -> Iterator[Hit]:
    for node, p in f.each("tracing"):
        if not p["cost_tracking"]:
            yield (
                node.id,
                f"{node.name} does not record what each call cost",
                update(node.id, cost_tracking=True),
            )


@rule("OP05")
def orphans(f: Facts) -> Iterator[Hit]:
    joined = {end for e in f.design.ir.edges for end in (e.from_, e.to)}
    for node in f.design.ir.nodes:
        if node.id not in joined and node.kind not in _STANDALONE:
            yield node.id, f"{node.name} has no connections", None


@rule("OP06")
def no_entry(f: Facts) -> Iterator[Hit]:
    if f.design.ir.nodes and not f.design.entries():
        yield None, "no entry point is joined to a caller", None
