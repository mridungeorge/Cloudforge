"""Operations figures and alerts from llm_calls (brief section 18). Covers NFR-15."""

from typing import Any

from cloudforge.metrics import summarise


def row(**values: Any) -> dict[str, Any]:
    return {
        "project_id": "p1",
        "trace_id": "t1",
        "task": "architect_turn",
        "cost_usd": "0.10",
        "created_at": "2026-12-01T10:00:00+00:00",
        "input_tokens": 100,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "tool_calls": [],
        "stop_reason": "end_turn",
        "used_fallback": False,
        "first_token_ms": 800,
        "total_ms": 9000,
    } | values


def test_figures_add_up() -> None:
    rows = [
        row(cache_write_tokens=2000),  # the first call of a turn writes the cache
        row(cache_read_tokens=1800, input_tokens=200, tool_calls='[{"name":"x","valid":true}]'),
        row(trace_id="t2", project_id="p2", created_at="2026-12-02T00:00:00+00:00",
            task="intent_router", cost_usd="0.01", stop_reason="refusal"),
    ]  # fmt: skip
    found = summarise(rows)
    assert found["cost_usd_by_day"] == {"2026-12-01": "0.20", "2026-12-02": "0.01"}
    assert found["cost_usd_by_project"] == {"p1": "0.20", "p2": "0.01"}
    assert found["cache_hit_rate"] == "0.9000"
    assert found["tool_error_rate"] == "0.0000"
    assert found["refusal_rate"] == "0.3333"
    assert found["p95_first_token_ms"] == 800
    assert found["alerts"] == []


def test_alerts_fire_on_the_brief_thresholds() -> None:
    bad_tools = '[{"name":"a","valid":false},{"name":"b","valid":true}]'
    rows = [
        row(cost_usd="5.50"),
        row(cache_read_tokens=10, input_tokens=990, tool_calls=bad_tools),
    ]
    alerts = summarise(rows, {"passed": 15, "total": 20, "target": 18})["alerts"]
    assert any("tool error rate" in a for a in alerts)
    assert any("cache hit rate" in a for a in alerts)
    assert any("USD 5" in a for a in alerts)
    assert any("eval" in a for a in alerts)


def test_nothing_logged_gives_empty_figures() -> None:
    found = summarise([])
    assert found["calls"] == 0 and found["cache_hit_rate"] is None and found["alerts"] == []
