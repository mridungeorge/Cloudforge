"""Keeps every live eval run (brief section 18): one results file per suite, model and prompt
version, so a regression shows up against the run before it, and one line per run in
history.jsonl, which the operations page reads to show the pass rate over time."""

import json
from pathlib import Path
from typing import Any

RESULTS = Path(__file__).resolve().parent / "results"
HISTORY = RESULTS / "history.jsonl"


def safe(text: str) -> str:
    return text.replace("/", "_").replace("\\", "_")


def record(suite: str, report: dict[str, Any], filename: str | None = None) -> Path:
    RESULTS.mkdir(exist_ok=True)
    name = filename or f"{suite}_{safe(report['model'])}_{safe(report['prompt_version'])}.json"
    path = RESULTS / name
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    line = {
        "suite": suite,
        "at": report["at"],
        "model": report["model"],
        "prompt_version": report["prompt_version"],
        "passed": report["passed"],
        "total": report["total"],
        "judge_average": report.get("judge_average"),
    }
    with HISTORY.open("a", encoding="utf-8") as file:
        file.write(json.dumps(line) + "\n")
    return path
