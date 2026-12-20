"""Eval results from the starter project, pasted back as evidence (AFR-14).

A live run of `evals/run.py` prints one line per suite:

    cloudforge-ai-lab 1 2026-12-20T03:00:00Z suite=answers passed=46 total=50 p95_ms=2140 \
        mode=live

(one line; wrapped here)

Pasted text is data. Only lines in that exact form are kept: suites that exist in the design,
whole numbers within bounds, and live runs only, because stub scores mean nothing. Every other
line is counted and dropped, so free text never reaches the blueprint, a prompt or a shell.
"""

import re

from pydantic import BaseModel

from cloudforge.ai.models import AiIR

MAX_LINES = 200
MAX_CHARS = 64_000
MAX_NUMBER = 10_000_000
_LINE = re.compile(
    r"cloudforge-ai-lab 1 (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) suite=([a-z0-9_]+) passed=(\d+) "
    r"total=(\d+) p95_ms=(\d+) mode=live"
)


class EvalResult(BaseModel):
    at: str
    suite: str
    passed: int
    total: int
    p95_ms: int

    def describe(self) -> str:
        share = self.passed / self.total
        return f"{self.passed}/{self.total} passed ({share:.0%}), p95 {self.p95_ms} ms per case"


class AttachedEvals(BaseModel):
    version: int
    created_at: str
    results: list[EvalResult]


def _one(line: str, ir: AiIR) -> EvalResult | None:
    match = _LINE.fullmatch(line.strip())
    if not match:
        return None
    at, suite = match.group(1), match.group(2)
    passed, total, p95 = (int(match.group(i)) for i in (3, 4, 5))
    suites = {n.id for n in ir.nodes if n.kind == "eval_suite"}
    if suite not in suites or not 0 < total <= MAX_NUMBER or passed > total or p95 > MAX_NUMBER:
        return None
    return EvalResult(at=at, suite=suite, passed=passed, total=total, p95_ms=p95)


def parse(text: str, ir: AiIR) -> tuple[list[EvalResult], int]:
    """The eval result lines in the text, and how many other non-empty lines were dropped."""
    found: list[EvalResult] = []
    skipped = 0
    for line in text[:MAX_CHARS].splitlines():
        if not line.strip():
            continue
        result = _one(line, ir) if len(found) < MAX_LINES else None
        if result is None:
            skipped += 1
        else:
            found.append(result)
    return found, skipped
