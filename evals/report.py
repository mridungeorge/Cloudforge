"""Turn the live eval results in evals/results into one Markdown report (portfolio task 7).

One row per suite, model and prompt version: pass rate, the judge's explanation score where the
suite has one, and what the run cost. Then the failures, grouped, so a reader sees what goes
wrong most often. Offline runs are never recorded, so everything here is a live model run.
Latency is not recorded by the eval runs, so the report does not show it.

    python evals/report.py [--results evals/results] [--out report.md]
"""

import argparse
import json
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

RESULTS = Path(__file__).resolve().parent / "results"


def _runs(folder: Path) -> list[tuple[str, dict[str, Any]]]:
    runs = []
    for path in sorted(folder.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "cases" in data and "model" in data:
            runs.append((path.stem, data))
    return runs


def _cost(cases: list[dict[str, Any]]) -> Decimal | None:
    costs = [Decimal(c["cost_usd"]) for c in cases if c.get("cost_usd") is not None]
    return sum(costs, Decimal(0)) if costs else None


def _shape(failure: str) -> str:
    """Group failures that differ only in names, numbers or quoted values."""
    return re.sub(r"\[.*?\]|'[^']*'|\"[^\"]*\"|\d+(\.\d+)?", "…", failure).strip()


def report(folder: Path) -> str:
    runs = _runs(folder)
    if not runs:
        return (
            "# Eval report\n\nNo live eval results yet: run `make evals` with model credentials.\n"
        )
    lines = [
        "# Eval report",
        "",
        "Live model runs recorded in `evals/results`. Offline runs check the harness only and are "
        "not recorded.",
        "",
        "| Run | Model | Prompt | Catalog | When | Passed | Judge (of 5) | Cost USD "
        "| USD per case |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    failures: Counter[str] = Counter()
    for name, run in runs:
        cases = run["cases"]
        cost = _cost(cases)
        each = (
            (cost / len(cases)).quantize(Decimal("0.0001")) if cost is not None and cases else None
        )
        lines.append(
            f"| {name} | {run['model']} | {run.get('prompt_version', '-')} "
            f"| {run.get('catalog_version', '-')} | {run.get('at', '-')[:10]} "
            f"| {run['passed']}/{run['total']} | {run.get('judge_average') or '-'} "
            f"| {cost if cost is not None else '-'} | {each if each is not None else '-'} |"
        )
        for case in cases:
            failures.update(_shape(f) for f in case.get("failures", []))
    lines += ["", "## Failures, most common first", ""]
    if failures:
        lines += ["| Failure | Cases |", "|---|---|"]
        lines += [f"| {text} | {count} |" for text, count in failures.most_common()]
    else:
        lines.append("None.")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=RESULTS)
    parser.add_argument("--out", type=Path, help="write here instead of printing")
    args = parser.parse_args()
    text = report(args.results)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
