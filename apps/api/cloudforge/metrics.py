"""Operations figures from llm_calls (brief section 18): cost, cache, errors, refusals, latency.

Alerts: tool error rate above 5%, cache hit rate below 50%, a design session costing USD 5 or
more, or a missed eval target. The cache rate is measured on architect_turn calls after the first
of each trace, where the prefix should already be cached; the target is 80%.

A turn is every call and tool execution under one trace id. Calls are logged when they finish, so
a turn runs from the first call's start (its log time less its duration) to the last call's end,
which counts the tools run between calls. A design session is one project's conversation.
"""

import json
import math
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

TOOL_ERROR_ALERT = Decimal("0.05")
CACHE_HIT_ALERT = Decimal("0.50")
CACHE_HIT_TARGET = Decimal("0.80")
COST_PER_SESSION_TARGET = Decimal("2")
COST_PER_SESSION_ALERT = Decimal("5")
FIRST_TOKEN_TARGET_MS = 2_000
TURN_TARGET_MS = 30_000
JUDGE_TARGET = Decimal("4.0")


def _p95(values: list[int]) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def _rate(part: int | Decimal, whole: int | Decimal) -> Decimal | None:
    return None if not whole else (Decimal(part) / Decimal(whole)).quantize(Decimal("0.0001"))


def _when(value: Any) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def turn_spans(rows: list[dict[str, Any]]) -> list[int]:
    """Milliseconds from the start of each architect turn's first call to the end of its last."""
    spans: dict[str, tuple[datetime, datetime]] = {}
    architect: set[str] = set()
    for row in rows:
        trace = str(row["trace_id"])
        end = _when(row["created_at"])
        start = end - timedelta(milliseconds=int(row.get("total_ms") or 0))
        if trace in spans:
            first, last = spans[trace]
            spans[trace] = (min(first, start), max(last, end))
        else:
            spans[trace] = (start, end)
        if row["task"] == "architect_turn":
            architect.add(trace)
    return [
        round((last - first).total_seconds() * 1000)
        for trace, (first, last) in spans.items()
        if trace in architect
    ]


def _median(values: list[Decimal]) -> Decimal | None:
    ordered = sorted(values)
    return ordered[len(ordered) // 2] if ordered else None


def summarise(
    rows: list[dict[str, Any]],
    evals: dict[str, Any] | None = None,
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    by_day: dict[str, Decimal] = defaultdict(Decimal)
    by_project: dict[str, Decimal] = defaultdict(Decimal)
    by_task: dict[str, Decimal] = defaultdict(Decimal)
    by_turn: dict[str, Decimal] = defaultdict(Decimal)
    tool_total = tool_bad = refusals = fallbacks = 0
    cached = uncached = 0
    first_tokens: list[int] = []
    totals: list[int] = []
    seen_traces: set[str] = set()
    for row in rows:
        cost = Decimal(str(row.get("cost_usd") or 0))
        by_day[str(row["created_at"])[:10]] += cost
        by_project[str(row["project_id"])] += cost
        by_task[str(row["task"])] += cost
        by_turn[str(row["trace_id"])] += cost
        calls = row.get("tool_calls") or []
        if isinstance(calls, str):
            calls = json.loads(calls)
        tool_total += len(calls)
        tool_bad += sum(not c.get("valid", True) for c in calls)
        refusals += row.get("stop_reason") == "refusal"
        fallbacks += bool(row.get("used_fallback"))
        if row["task"] == "architect_turn":
            if row["trace_id"] in seen_traces:
                read = int(row.get("cache_read_tokens") or 0)
                cached += read
                uncached += int(row.get("input_tokens") or 0) + int(
                    row.get("cache_write_tokens") or 0
                )
            seen_traces.add(row["trace_id"])
            if row.get("first_token_ms") is not None:
                first_tokens.append(int(row["first_token_ms"]))
            if row.get("total_ms") is not None:
                totals.append(int(row["total_ms"]))
    turns = turn_spans(rows)
    tool_error = _rate(tool_bad, tool_total)
    cache_hit = _rate(cached, cached + uncached)
    median = _median(list(by_turn.values()))
    session_median = _median(list(by_project.values()))
    p95_turn = _p95(turns)
    p95_first = _p95(first_tokens)
    figures = {
        "calls": len(rows),
        "cost_usd_by_day": {k: str(v) for k, v in sorted(by_day.items())},
        "cost_usd_by_project": {k: str(v) for k, v in sorted(by_project.items())},
        "cost_usd_by_task": {k: str(v) for k, v in sorted(by_task.items())},
        "median_cost_usd_per_turn": str(median) if median is not None else None,
        "median_cost_usd_per_session": str(session_median) if session_median is not None else None,
        "cache_hit_rate": cache_hit,
        "cache_hit_target": str(CACHE_HIT_TARGET),
        "cache_hit_target_met": None if cache_hit is None else cache_hit >= CACHE_HIT_TARGET,
        "tool_error_rate": tool_error,
        "refusal_rate": _rate(refusals, len(rows)),
        "fallback_rate": _rate(fallbacks, len(rows)),
        "p95_first_token_ms": p95_first,
        "p95_call_ms": _p95(totals),
        "p95_turn_ms": p95_turn,
        "targets": {
            "p95_first_token_ms": FIRST_TOKEN_TARGET_MS,
            "p95_turn_ms": TURN_TARGET_MS,
            "median_cost_usd_per_session": str(COST_PER_SESSION_TARGET),
            "cache_hit_rate": str(CACHE_HIT_TARGET),
        },
        "evals": evals,
        "eval_history": history or [],
    }
    alerts = []
    if tool_error is not None and tool_error > TOOL_ERROR_ALERT:
        alerts.append(f"tool error rate {tool_error} is above {TOOL_ERROR_ALERT}")
    if cache_hit is not None and cache_hit < CACHE_HIT_ALERT:
        alerts.append(f"cache hit rate {cache_hit} is below {CACHE_HIT_ALERT}")
    dear = [p for p, v in by_project.items() if v >= COST_PER_SESSION_ALERT]
    if dear:
        alerts.append(f"{len(dear)} design session(s) cost USD {COST_PER_SESSION_ALERT} or more")
    if p95_turn is not None and p95_turn > TURN_TARGET_MS:
        alerts.append(f"p95 turn time {p95_turn} ms is over {TURN_TARGET_MS} ms")
    if p95_first is not None and p95_first > FIRST_TOKEN_TARGET_MS:
        alerts.append(f"p95 first token {p95_first} ms is over {FIRST_TOKEN_TARGET_MS} ms")
    if evals and evals.get("passed", 0) < evals.get("target", 0):
        alerts.append(f"the latest eval run passed {evals['passed']} of {evals['total']}")
    judged = evals.get("judge_average") if evals else None
    if judged is not None and Decimal(str(judged)) < JUDGE_TARGET:
        alerts.append(f"explanation quality averaged {judged}, under {JUDGE_TARGET}")
    figures["alerts"] = alerts
    return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in figures.items()}
