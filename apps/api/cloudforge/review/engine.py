"""Run every rule and return findings by lens and severity."""

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from cloudforge.availability.engine import Availability, assess
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.pricing.engine import Estimate, estimate
from cloudforge.pricing.models import PriceBook
from cloudforge.priorities import severity_overrides
from cloudforge.review.controls import Control, load_controls
from cloudforge.review.rules import RULES, Facts

Severity = Literal["high", "medium", "low"]
Lens = Literal["availability", "reliability", "confidentiality", "identity", "cost", "operations"]
_ORDER = {"high": 0, "medium": 1, "low": 2}


class RuleSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    lens: Lens
    severity: Severity
    title: str


class Finding(BaseModel):
    rule_id: str
    lens: Lens
    severity: Severity
    title: str
    node_id: str | None
    detail: str
    fix: list[dict[str, Any]] | None
    controls: list[Control] = []  # published controls this check helps with (section 20)


class Review(BaseModel):
    findings: list[Finding]
    high: int
    medium: int
    low: int


@lru_cache
def load_rules(path: Path) -> dict[str, RuleSpec]:
    entries = yaml.safe_load(path.read_text("utf-8"))["rules"]
    specs = {e["id"]: RuleSpec.model_validate(e) for e in entries}
    if set(specs) != set(RULES):
        raise ValueError(f"rules and conditions differ: {sorted(set(specs) ^ set(RULES))}")
    return specs


def review(
    ir: ArchitectureIR,
    catalog: Catalog,
    availability: Availability,
    cost: Estimate | None,
) -> Review:
    specs = load_rules(catalog.root / "rules" / "review.yaml")
    tags = load_controls(catalog.root).rules
    facts = Facts(ir, catalog, availability, cost)
    raised = severity_overrides(catalog, ir.requirements.priorities)
    findings = [
        Finding(
            rule_id=spec.id,
            lens=spec.lens,
            severity=raised.get(spec.id, spec.severity),
            title=spec.title,
            node_id=node_id,
            detail=detail,
            fix=fix,
            controls=tags.get(spec.id, []),
        )
        for spec in specs.values()
        for node_id, detail, fix in RULES[spec.id](facts)
    ]
    findings.sort(key=lambda f: (_ORDER[f.severity], f.rule_id, f.node_id or ""))
    count = {level: sum(f.severity == level for f in findings) for level in _ORDER}
    return Review(findings=findings, **count)


def evaluate_design(
    ir: ArchitectureIR, catalog: Catalog, book: PriceBook | None, cloud: str = "aws"
) -> tuple[Estimate | None, Availability, Review]:
    """Cost, availability and review together, the way the UI and the agent need them."""
    cost = estimate(ir, catalog, book) if book else None
    availability = assess(ir, catalog, book, cloud)
    return cost, availability, review(ir, catalog, availability, cost)
