"""Run every eval suite in evals/<suite>/cases.jsonl.

    python evals/run.py --offline   the stub model answers. This proves the harness runs end to
                                    end. The score means nothing.
    python evals/run.py             the configured model answers (APP_MODEL=live). The score is
                                    compared with the suite's threshold, and a suite marked as a
                                    gate fails the run when it is below.

A case is one JSON object per line: {"input": "...", "expect_contains": ["..."]}.
Replace the starter cases with real, labelled examples before you trust any number from this.

A live run also prints one "cloudforge-ai-lab" line per suite. Paste those lines into the design's
lab evidence in CloudForge to attach the measured score and latency to its blueprint.
"""

import argparse
import json
import math
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from app.design import Design, Node  # noqa: E402
from app.pipeline import Result, Runtime  # noqa: E402
from app.tracing import Tracer  # noqa: E402


def passes(case: dict[str, object], result: Result) -> bool:
    wanted = case.get("expect_contains", [])
    assert isinstance(wanted, list)
    if case.get("expect_blocked"):
        return result.blocked is not None
    return all(str(text).lower() in result.text.lower() for text in wanted)


def p95(values: list[int]) -> int:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)] if ordered else 0


def run_suite(runtime: Runtime, suite: Node) -> tuple[int, int, list[int]]:
    targets = runtime.design.callees(suite.id, carries=("evaluates",))
    lines = (ROOT / "evals" / suite.id / "cases.jsonl").read_text("utf-8").splitlines()
    cases = [json.loads(line) for line in lines if line.strip()]
    passed = total = 0
    took: list[int] = []
    for target in targets:
        for case in cases:
            started = time.monotonic()
            result = runtime.walk(target, str(case["input"]), Result(""))
            took.append(round((time.monotonic() - started) * 1000))
            total += 1
            passed += passes(case, result)
    return passed, total, took


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="use the stub model")
    args = parser.parse_args()
    if args.offline:
        os.environ["APP_MODEL"] = "stub"
    design = Design()
    runtime = Runtime(design, tracer=Tracer(None))
    failed = False
    for suite in design.of("eval_suite"):
        passed, total, took = run_suite(runtime, suite)
        share = passed / total if total else 0.0
        threshold = float(suite.props["threshold"])
        print(f"{suite.id}: {passed}/{total} passed, threshold {threshold}")
        if not total:
            print("  no cases or nothing to test: join the suite to a component and add cases")
        if not args.offline and suite.props["ci_gate"] and share < threshold:
            failed = True
        if not args.offline and total:
            at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            print(
                f"cloudforge-ai-lab 1 {at} suite={suite.id} passed={passed} total={total} "
                f"p95_ms={p95(took)} mode=live"
            )
    if args.offline:
        print("offline run: the harness completed. Scores from the stub model mean nothing.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
