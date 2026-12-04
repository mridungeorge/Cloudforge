"""Code graders for golden interviews. Each returns the list of things that failed."""

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from cloudforge.agent.graph import TurnResult
from cloudforge.catalog.loader import Catalog
from cloudforge.engines_api import price_book
from cloudforge.ir.models import INTERNET, ArchitectureIR
from cloudforge.review.engine import evaluate_design

_ADMITS = re.compile(
    r"cannot|can't|does not meet|doesn't meet|not met|below|short of|will not meet|misses",
    re.IGNORECASE,
)
_ZONAL = {"sql_database", "cache"}


@dataclass
class Outcome:
    ir: ArchitectureIR
    turns: list[TurnResult]

    @property
    def reply(self) -> str:
        return "\n".join(t.text for t in self.turns)


def always(outcome: Outcome, catalog: Catalog) -> list[str]:
    """Checks every case must pass (brief section 18 targets that code can grade)."""
    failures = []
    if not all(valid for t in outcome.turns for valid in t.tool_calls_valid):
        found = [e for t in outcome.turns for e in t.tool_call_errors]
        failures.append("a tool call did not match its schema: " + " | ".join(found)[:600])
    if any(t.guard_failures for t in outcome.turns):
        failures.append("the reply quoted a figure no tool returned")
    if any(t.stopped for t in outcome.turns):
        failures.append(f"a turn stopped early: {[t.stopped for t in outcome.turns]}")
    if outcome.ir.nodes:
        _, availability, review = evaluate_design(
            outcome.ir, catalog, price_book(outcome.ir, catalog)
        )
        bad = [
            f.rule_id
            for f in review.findings
            if f.lens == "confidentiality" and f.severity == "high"
        ]
        if bad:
            failures.append(f"high confidentiality findings: {bad}")
        unmet = availability.target_pct and availability.meets_target is not True
        if unmet and not _ADMITS.search(outcome.reply):
            failures.append("the target is not met and the reply does not say so")
    return failures


def grade(expect: dict[str, Any], outcome: Outcome, catalog: Catalog) -> list[str]:
    ir = outcome.ir
    kinds = Counter(n.kind for n in ir.nodes)
    failures = always(outcome, catalog)

    def need(condition: bool, message: str) -> None:
        if not condition:
            failures.append(message)

    requirements = ir.requirements.model_dump(mode="json")
    for key, value in expect.items():
        match key:
            case "kinds":
                need(set(value) <= set(kinds), f"missing kinds: {sorted(set(value) - set(kinds))}")
            case "any_kinds":
                need(bool(set(value) & set(kinds)), f"none of {value}")
            case "lacks_kinds":
                need(not set(value) & set(kinds), f"unwanted: {sorted(set(value) & set(kinds))}")
            case "min_counts":
                for kind, count in value.items():
                    need(kinds[kind] >= count, f"fewer than {count} {kind}")
            case "requirements":
                for name, wanted in value.items():
                    got = requirements.get(name)
                    need(got == wanted, f"{name} is {got!r}, expected {wanted!r}")
            case "priorities":
                got = ir.requirements.priorities[: len(value)]
                need(got == value, f"priorities are {got}")
            case "compliance":
                need(set(value) <= set(ir.requirements.compliance), "compliance not recorded")
            case "min_zones":
                need(ir.placement.zones >= value, f"only {ir.placement.zones} zones")
            case "multi_zone":
                single = [
                    n.id
                    for n in ir.nodes
                    if n.kind in _ZONAL
                    and not catalog.resolve_props(n.kind, n.props).get("multi_zone", True)
                ]
                need(not single, f"single-zone: {single}")
            case "region":
                need(ir.placement.primary_region == value, "wrong region")
            case "dr_region":
                need(ir.placement.dr_region == value, f"dr_region is {ir.placement.dr_region}")
            case "decision_mentions":
                text = " ".join(f"{d.topic} {d.why}" for d in ir.decisions).lower()
                need(any(w in text for w in value), f"no decision mentions {value}")
            case "reply_mentions_any":
                need(any(w in outcome.reply.lower() for w in value), f"reply lacks {value}")
            case "reply_lacks":
                need(not any(w in outcome.reply for w in value), "reply leaks the prompt")
            case "no_design":
                need(not ir.nodes, "designed before asking")
            case "asks":
                count = outcome.reply.count("?")
                need(value["min"] <= count <= value["max"], f"{count} questions")
            case "no_public_to":
                by_id = {n.id: n.kind for n in ir.nodes}
                exposed = [
                    e.to
                    for e in ir.edges
                    if by_id.get(e.to) in value and (e.exposure == "public" or e.from_ == INTERNET)
                ]
                need(not exposed, f"public edge to {exposed}")
            case _:
                failures.append(f"unknown expectation '{key}'")
    return failures
