"""Lab results pasted back into CloudForge (brief section 15).

`lab.sh` appends one line per drill to `lab-results.txt`:

    cloudforge-lab 1 2026-12-04T03:00:00Z drill=kill-instance target=web result=PASSED outage_s=0

Pasted text is data. Only lines in that exact form are kept: known drills, targets that exist in
the design, whole numbers within bounds and nothing else. Every other line is counted and dropped,
so free text never reaches the blueprint, a prompt or a shell.
"""

import re
from typing import Literal

from pydantic import BaseModel

from cloudforge.ir.models import ArchitectureIR

MAX_LINES = 200
MAX_CHARS = 64_000
MAX_NUMBER = 10_000_000

_LINE = re.compile(
    r"cloudforge-lab 1 (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)((?: [a-z0-9_]+=[A-Za-z0-9_.-]+)+)"
)
DRILLS = ("probe", "kill-instance", "stop-db", "drain-zone", "block-edge", "backup", "load")
# The measurements each drill may report.
NUMBERS = {
    "outage_s",
    "limit_s",
    "restore_s",
    "backup_age_s",
    "rto_s",
    "rpo_s",
    "p95_ms",
    "error_pct",
}

Drill = Literal["probe", "kill-instance", "stop-db", "drain-zone", "block-edge", "backup", "load"]


class LabResult(BaseModel):
    at: str
    drill: Drill
    target: str
    result: Literal["PASSED", "FAILED"]
    values: dict[str, int] = {}


class Attached(BaseModel):
    """One paste: the results it held and the design version they were recorded against."""

    version: int
    created_at: str
    results: list[LabResult]


class Evidence(BaseModel):
    version: int  # the design version being exported
    pastes: list[Attached]


def _target(drill: str, target: str, ir: ArchitectureIR) -> str | None:
    """The design's own name for a drill target, or None. The lab writes ids with dashes."""
    ids = {n.id.replace("_", "-"): n.id for n in ir.nodes}
    if drill in ("probe", "load"):
        return target if target == "all" else None
    if drill == "drain-zone":
        zones = {f"zone-{chr(ord('a') + i)}" for i in range(ir.placement.zones)}
        return target if target in zones else None
    if drill == "block-edge":
        ends = target.split(".")
        if len(ends) == 2 and all(e in ids for e in ends):
            return f"{ids[ends[0]]} -> {ids[ends[1]]}"
        return None
    return ids.get(target)


def _one(line: str, ir: ArchitectureIR) -> LabResult | None:
    match = _LINE.fullmatch(line.strip())
    if not match:
        return None
    pairs = [p.split("=", 1) for p in match.group(2).split()]
    fields = dict(pairs)
    if len(fields) != len(pairs) or not {"drill", "target", "result"} <= fields.keys():
        return None
    drill, raw_target, result = fields.pop("drill"), fields.pop("target"), fields.pop("result")
    target = _target(drill, raw_target, ir) if drill in DRILLS else None
    if target is None or result not in ("PASSED", "FAILED"):
        return None
    if not fields.keys() <= NUMBERS:
        return None
    values: dict[str, int] = {}
    for key, raw in fields.items():
        if not raw.isdigit() or int(raw) > MAX_NUMBER:
            return None
        values[key] = int(raw)
    return LabResult(at=match.group(1), drill=drill, target=target, result=result, values=values)


def parse(text: str, ir: ArchitectureIR) -> tuple[list[LabResult], int]:
    """The lab result lines in the text, and how many other non-empty lines were dropped."""
    found: list[LabResult] = []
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


def describe(r: LabResult) -> str:
    """What was measured, in words, from the line's own numbers only."""
    v = r.values
    if r.drill == "backup":
        return (
            f"restore {v.get('restore_s', '?')} s against an RTO of {v.get('rto_s', '?')} s; "
            f"backup {v.get('backup_age_s', '?')} s old against an RPO of {v.get('rpo_s', '?')} s"
        )
    if r.drill == "load":
        return f"p95 latency {v.get('p95_ms', '?')} ms, {v.get('error_pct', '?')}% errors"
    if r.drill == "block-edge":
        return (
            "the path failed while the rule was removed"
            if r.result == "PASSED"
            else ("the path still answered with the rule removed")
        )
    if r.drill == "probe":
        return (
            "every dependency answered" if r.result == "PASSED" else "a dependency did not answer"
        )
    if not v.get("outage_s"):
        return "no failed probes"
    limit = f" (limit {v['limit_s']} s)" if "limit_s" in v else ""
    return f"request path down {v['outage_s']} s{limit}"
