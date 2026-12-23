"""List-price estimate for an AI design on one lens (AI brief section 7; AFR-05).

Tokens and prices only. Nothing is guessed: a part with no price row is listed as
"price unavailable" and the estimate is marked incomplete.
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import BaseModel

from cloudforge.ai.graph import Design
from cloudforge.ai.lenses import LensData, Prices
from cloudforge.ai.models import AiNode

HOURS_PER_MONTH = Decimal(730)
DAYS_PER_MONTH = HOURS_PER_MONTH / 24
MILLION = Decimal(1_000_000)
CENT = Decimal("0.01")
# Parts that are a metered service whichever platform runs them.
_ALWAYS_METERED = {
    "reranker": "searches",
    "speech_to_text": "audio minutes",
    "text_to_speech": "characters",
    "vector_index": "stored vectors",
    "keyword_index": "stored documents",
    "self_hosted_inference": "GPU hours",
    "fine_tune_job": "training tokens (millions)",
}
# Parts that cost money only where the platform sells them as a service.
_METERED_WHEN_MANAGED = {
    "input_guardrail",
    "output_guardrail",
    "ai_gateway",
    "code_sandbox",
    "tracing",
    "eval_suite",
    "agent_loop",
    "mcp_server",
}


class CostLine(BaseModel):
    node_id: str
    label: str
    quantity: Decimal
    unit: str
    unit_usd: Decimal | None
    monthly_usd: Decimal | None
    source_url: str | None = None
    checked: str | None = None
    note: str | None = None


class AiEstimate(BaseModel):
    lens: str
    requests_per_month: Decimal
    lines: list[CostLine]
    monthly_usd: Decimal
    """The lines that have a price. See ``complete``."""
    complete: bool
    low_usd: Decimal
    high_usd: Decimal
    per_request_usd: Decimal | None
    per_1000_requests_usd: Decimal | None
    unpriced: list[str]
    assumptions: list[str]
    label: str = "list-price estimate, excluding tax, support plans and negotiated discounts"


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _dec(value: Any) -> Decimal:
    return Decimal(str(value))


def _token_line(
    node: AiNode,
    label: str,
    tokens: Decimal,
    rate: Decimal | None,
    url: str | None,
    checked: str,
    missing: str,
) -> CostLine:
    millions = tokens / MILLION
    return CostLine(
        node_id=node.id,
        label=label,
        quantity=millions.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP),
        unit="million tokens",
        unit_usd=rate,
        monthly_usd=None if rate is None else _money(millions * rate),
        source_url=url,
        checked=checked if rate is not None else None,
        note=None if rate is not None else missing,
    )


def _chat_lines(design: Design, node: AiNode, lens: LensData, requests: Decimal) -> list[CostLine]:
    props, usage = design.props(node.id), design.usage(node.id)
    model = lens.chat_model(node, props)
    share = usage["request_share"]
    if design.is_fallback(node.id) and "request_share" not in node.usage:
        share = 0  # called only when the model it backs up fails
    calls = requests * _dec(share) * _dec(usage["calls_per_request"])
    tokens_in = calls * usage["input_tokens_per_call"]
    tokens_out = calls * usage["output_tokens_per_call"]
    cached = (
        tokens_in * _dec(usage["cached_input_share"]) if props["prompt_caching"] else Decimal(0)
    )
    if props["batch"]:
        cached = Decimal(0)  # the two discounts are not combined here
    if model is None:
        missing = f"no model for the {props['tier']} tier on this platform"
        url, prices = None, Prices()
    else:
        long = model.long_prompt
        over = long is not None and usage["input_tokens_per_call"] > long.over_tokens
        prices = (long.prices if long and over else model.prices) or Prices()
        url = model.price_url
        missing = f"no published price for {model.title} on this platform"
    rate_in = prices.batch_input if props["batch"] else prices.input
    rate_out = prices.batch_output if props["batch"] else prices.output
    name = f"{node.name} ({model.title})" if model else node.name
    checked = lens.models.checked
    lines = [
        _token_line(node, f"{name}: input", tokens_in - cached, rate_in, url, checked, missing),
        _token_line(node, f"{name}: output", tokens_out, rate_out, url, checked, missing),
    ]
    if cached:
        lines.insert(
            1,
            _token_line(
                node, f"{name}: cached input", cached, prices.cache_read, url, checked, missing
            ),
        )
    return lines


def _embedding_line(design: Design, node: AiNode, lens: LensData, requests: Decimal) -> CostLine:
    model = lens.embedding_model(node)
    tokens = requests * design.usage(node.id)["query_tokens_per_request"]
    for pipeline in design.callers(node.id, frozenset({"documents"})):
        usage = design.usage(pipeline.id)
        tokens += Decimal(usage["documents_per_month"]) * usage["tokens_per_document"]
    rate = model.prices.input if model and model.prices else None
    missing = (
        "this platform has no embedding model of its own; price it with the provider you choose"
        if model is None
        else f"no published price for {model.title} on this platform"
    )
    name = f"{node.name} ({model.title})" if model else node.name
    url = model.price_url if model else None
    return _token_line(
        node, f"{name}: queries and ingestion", tokens, rate, url, lens.models.checked, missing
    )


def _quantity(design: Design, node: AiNode, requests: Decimal) -> Decimal:
    usage = design.usage(node.id)
    match node.kind:
        case "reranker":
            return requests
        case "speech_to_text":
            return requests * _dec(usage["audio_minutes_per_request"])
        case "text_to_speech":
            return requests * _dec(usage["characters_per_request"])
        case "vector_index":
            return Decimal(usage["stored_vectors"])
        case "keyword_index":
            return Decimal(usage["stored_documents"])
        case "self_hosted_inference":
            props = design.props(node.id)
            gpus: int = props["gpus_per_replica"] * props["replicas"]
            return _dec(usage["hours_per_month"]) * gpus
        case "fine_tune_job":
            return _dec(usage["training_tokens_millions"]) * _dec(usage["runs_per_month"])
    return requests


def _unpriced_line(design: Design, node: AiNode, lens: LensData, requests: Decimal) -> CostLine:
    service = lens.service(node.kind)
    where = service.service if service and service.service else None
    note = (
        f"no price row yet for {where}"
        if where
        else "this platform has no service of its own for this; price it with the one you choose"
    )
    return CostLine(
        node_id=node.id,
        label=f"{node.name}: {where}" if where else node.name,
        quantity=_quantity(design, node, requests).quantize(CENT, rounding=ROUND_HALF_UP),
        unit=_ALWAYS_METERED.get(node.kind, "requests"),
        unit_usd=None,
        monthly_usd=None,
        note=note,
    )


def _lines(design: Design, lens: LensData, requests: Decimal) -> list[CostLine]:
    lines: list[CostLine] = []
    for node in design.ir.nodes:
        if node.kind == "chat_model":
            lines += _chat_lines(design, node, lens, requests)
        elif node.kind == "embedding_model":
            lines.append(_embedding_line(design, node, lens, requests))
        elif node.kind in _ALWAYS_METERED or (
            node.kind in _METERED_WHEN_MANAGED
            and (service := lens.service(node.kind)) is not None
            and service.billed
        ):
            lines.append(_unpriced_line(design, node, lens, requests))
    return lines


def _total(lines: list[CostLine]) -> Decimal:
    return sum((line.monthly_usd for line in lines if line.monthly_usd is not None), Decimal(0))


def estimate(design: Design, lens: LensData) -> AiEstimate:
    per_day = design.ir.requirements.requests_per_day
    requests = Decimal(per_day or 0) * DAYS_PER_MONTH
    lines = _lines(design, lens, requests)
    total = _total(lines)
    unpriced = sorted({line.label for line in lines if line.monthly_usd is None})
    assumptions = [
        f"{HOURS_PER_MONTH} hours a month, so {DAYS_PER_MONTH.quantize(CENT)} days.",
        "Token counts per call are the stated averages on each model; change them on the node.",
        "Writing to the prompt cache is not priced: it depends on how often the cached text "
        "changes. Cached reads are priced at the cache-read rate.",
        "Your own code (workflows, tools, endpoints) is hosting cost, priced in a cloud design.",
        "The range re-runs the estimate at half and at twice the stated requests.",
    ]
    if per_day is None:
        assumptions.insert(0, "Requests per day is not set, so usage-based lines are zero.")
    return AiEstimate(
        lens=lens.info.lens,
        requests_per_month=requests.quantize(CENT, rounding=ROUND_HALF_UP),
        lines=lines,
        monthly_usd=total,
        complete=not unpriced and per_day is not None,
        low_usd=_total(_lines(design, lens, requests / 2)),
        high_usd=_total(_lines(design, lens, requests * 2)),
        per_request_usd=(total / requests).quantize(Decimal("0.000001")) if requests else None,
        per_1000_requests_usd=_money(total / requests * 1000) if requests else None,
        unpriced=unpriced,
        assumptions=assumptions,
    )
