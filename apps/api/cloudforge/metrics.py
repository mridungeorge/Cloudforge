"""Operations figures from llm_calls (brief section 18): cost, cache, errors, refusals, latency.

Alerts: tool error rate above 5%, cache hit rate below 50%, or a missed nightly eval target. The
cache rate is measured on architect_turn calls after the first of each trace, where the prefix
should already be cached.
"""

import json
import math
from collections import defaultdict
from decimal import Decimal
from typing import Any

TOOL_ERROR_ALERT = Decimal("0.05")
CACHE_HIT_ALERT = Decimal("0.50")
COST_PER_SESSION_ALERT = Decimal("5")


def _p95(values: list[int]) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def _rate(part: int | Decimal, whole: int | Decimal) -> Decimal | None:
    return None if not whole else (Decimal(part) / Decimal(whole)).quantize(Decimal("0.0001"))


def summarise(rows: list[dict[str, Any]], evals: dict[str, Any] | None = None) -> dict[str, Any]:
    by_day: dict[str, Decimal] = defaultdict(Decimal)
    by_project: dict[str, Decimal] = defaultdict(Decimal)
    by_task: dict[str, Decimal] = defaultdict(Decimal)
    by_session: dict[str, Decimal] = defaultdict(Decimal)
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
        by_session[str(row["trace_id"])] += cost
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
    tool_error = _rate(tool_bad, tool_total)
    cache_hit = _rate(cached, cached + uncached)
    sessions = sorted(by_session.values())
    median = sessions[len(sessions) // 2] if sessions else None
    figures = {
        "calls": len(rows),
        "cost_usd_by_day": {k: str(v) for k, v in sorted(by_day.items())},
        "cost_usd_by_project": {k: str(v) for k, v in sorted(by_project.items())},
        "cost_usd_by_task": {k: str(v) for k, v in sorted(by_task.items())},
        "median_cost_usd_per_turn": str(median) if median is not None else None,
        "cache_hit_rate": cache_hit,
        "tool_error_rate": tool_error,
        "refusal_rate": _rate(refusals, len(rows)),
        "fallback_rate": _rate(fallbacks, len(rows)),
        "p95_first_token_ms": _p95(first_tokens),
        "p95_turn_ms": _p95(totals),
        "evals": evals,
    }
    alerts = []
    if tool_error is not None and tool_error > TOOL_ERROR_ALERT:
        alerts.append(f"tool error rate {tool_error} is above {TOOL_ERROR_ALERT}")
    if cache_hit is not None and cache_hit < CACHE_HIT_ALERT:
        alerts.append(f"cache hit rate {cache_hit} is below {CACHE_HIT_ALERT}")
    dear = [t for t, v in by_session.items() if v >= COST_PER_SESSION_ALERT]
    if dear:
        alerts.append(f"{len(dear)} turn(s) cost USD {COST_PER_SESSION_ALERT} or more")
    if evals and evals.get("passed", 0) < evals.get("target", 0):
        alerts.append(f"the latest eval run passed {evals['passed']} of {evals['total']}")
    figures["alerts"] = alerts
    return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in figures.items()}
