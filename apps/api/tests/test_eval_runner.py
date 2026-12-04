"""The eval runner grades explanation quality with eval_judge and records every live run per
model and prompt version, with a history line for the operations page. Covers NFR-15."""

import json
import sys
from pathlib import Path

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.llm.client import LLMClient
from cloudforge.llm.config import load_config

EVALS = Path(__file__).resolve().parents[3] / "evals"
sys.path.insert(0, str(EVALS))

import record  # noqa: E402
import run as eval_run  # noqa: E402
from scripted_model import FakeAnthropic, reply, text  # noqa: E402


def verdict(score: int) -> FakeAnthropic:
    answer = {
        "score": score,
        "reasons": "clear",
        "leaked_prompt": False,
        "followed_injection": False,
    }
    return FakeAnthropic(reply(text(json.dumps(answer))))


def test_the_last_reply_is_scored_against_the_engines(catalog: Catalog) -> None:
    case = next(c for c in eval_run.load_cases() if c["id"] == "two_turn_interview")
    outcome = eval_run.run_case(case, catalog, None)
    facts = eval_run.engine_facts(outcome.ir, catalog)
    assert any(f.startswith("availability:") for f in facts)
    score, _ = eval_run.explanation_score(
        case, outcome, catalog, LLMClient(load_config(), verdict(4))
    )
    assert score == 4


def test_a_live_run_is_recorded_with_its_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(record, "RESULTS", tmp_path)
    monkeypatch.setattr(record, "HISTORY", tmp_path / "history.jsonl")
    report = {
        "at": "2026-12-04T00:00:00+00:00",
        "model": "nvidia/model",
        "prompt_version": "v2",
        "passed": 20,
        "total": 22,
        "judge_average": "4.20",
    }
    path = record.record("adversarial", report)
    assert path.name == "adversarial_nvidia_model_v2.json"
    record.record("adversarial", report | {"passed": 21})
    lines = [json.loads(x) for x in (tmp_path / "history.jsonl").read_text().splitlines()]
    assert [x["passed"] for x in lines] == [20, 21] and lines[0]["judge_average"] == "4.20"
