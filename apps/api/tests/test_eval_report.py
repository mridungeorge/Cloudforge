"""The eval report (ANFR-05, NFR-05): pass rate, judge score and cost per run come from the
recorded results, and failures that differ only in names or numbers are counted together."""

import json
from pathlib import Path

from report import report


def _run(folder: Path, name: str, cases: list[dict[str, object]], passed: int) -> None:
    data = {
        "mode": "live",
        "at": "2026-12-21T00:00:00+00:00",
        "model": "vendor/model",
        "prompt_version": "architect_turn.v1",
        "catalog_version": "0.32.0",
        "passed": passed,
        "total": len(cases),
        "judge_average": "4.20",
        "cases": cases,
    }
    (folder / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")


def test_each_run_shows_its_pass_rate_judge_score_and_cost(tmp_path: Path) -> None:
    _run(
        tmp_path,
        "golden",
        [
            {"id": "a", "failures": [], "cost_usd": "0.10"},
            {"id": "b", "failures": [], "cost_usd": "0.30"},
        ],
        passed=2,
    )
    text = report(tmp_path)
    row = "| golden | vendor/model | architect_turn.v1 | 0.32.0 | 2026-12-21 | 2/2 | 4.20 | 0.40 |"
    assert f"{row} 0.2000 |" in text
    assert "None." in text


def test_failures_that_differ_only_in_details_are_counted_together(tmp_path: Path) -> None:
    _run(
        tmp_path,
        "golden",
        [
            {"id": "a", "failures": ["a turn stopped early: ['tool_rounds']"], "cost_usd": "0.10"},
            {"id": "b", "failures": ["a turn stopped early: ['max_tokens']"], "cost_usd": "0.10"},
        ],
        passed=0,
    )
    assert "| a turn stopped early: … | 2 |" in report(tmp_path)


def test_no_results_says_how_to_get_them(tmp_path: Path) -> None:
    (tmp_path / "history.jsonl").write_text("", encoding="utf-8")
    assert "No live eval results yet" in report(tmp_path)
