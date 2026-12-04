"""Operations figures and alerts from llm_calls (brief section 18). Covers NFR-15."""

from typing import Any

from cloudforge.metrics import summarise, turn_spans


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


def test_a_turn_runs_from_its_first_call_to_its_last_including_tools() -> None:
    # Calls are logged when they end: the first ends 10:00:02 after 2 s, the last 10:00:20.
    rows = [
        row(created_at="2026-12-01T10:00:02+00:00", total_ms=2000, task="intent_router"),
        row(created_at="2026-12-01T10:00:09+00:00", total_ms=5000),
        row(created_at="2026-12-01T10:00:20+00:00", total_ms=4000),
        row(trace_id="t9", task="design_critic", created_at="2026-12-01T11:00:00+00:00"),
    ]
    assert turn_spans(rows) == [20_000]  # the critic's trace has no architect turn
    assert summarise(rows)["p95_turn_ms"] == 20_000


def test_a_slow_turn_and_a_dear_session_alert() -> None:
    rows = [
        row(created_at="2026-12-01T10:00:00+00:00", total_ms=1000, cost_usd="2.00"),
        row(created_at="2026-12-01T10:00:40+00:00", total_ms=1000, cost_usd="2.00"),
        row(trace_id="t2", created_at="2026-12-01T10:05:00+00:00", cost_usd="1.50"),
    ]
    found = summarise(rows)
    assert found["median_cost_usd_per_session"] == "5.50"  # p1 is one design session
    assert any("design session" in a for a in found["alerts"])
    assert any("p95 turn time" in a for a in found["alerts"])


def test_the_cache_target_and_eval_history_are_reported() -> None:
    rows = [row(cache_write_tokens=2000), row(cache_read_tokens=700, input_tokens=300)]
    history = [{"suite": "golden", "at": "2026-12-01T00:00:00+00:00", "passed": 19, "total": 22}]
    found = summarise(rows, None, history)
    assert found["cache_hit_rate"] == "0.7000" and found["cache_hit_target_met"] is False
    assert found["eval_history"] == history


def test_a_low_explanation_score_alerts() -> None:
    evals = {"passed": 20, "total": 22, "target": 18, "judge_average": "3.60"}
    assert any("explanation quality" in a for a in summarise([], evals)["alerts"])
