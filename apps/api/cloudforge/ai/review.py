"""Run every AI rule and return findings by lens and severity (AFR-08)."""

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from cloudforge.ai.availability import AiAvailability, assess
from cloudforge.ai.context import ContextBudget, budgets
from cloudforge.ai.cost import AiEstimate, estimate
from cloudforge.ai.graph import Design
from cloudforge.ai.latency import LatencyBudget, budget
from cloudforge.ai.lenses import LensData
from cloudforge.ai.rules import RULES, Facts

Severity = Literal["high", "medium", "low"]
ReviewLens = Literal["quality", "safety", "privacy", "reliability", "cost", "operations"]
_ORDER = {"high": 0, "medium": 1, "low": 2}


class AiRuleSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    lens: ReviewLens
    severity: Severity
    title: str
    lessons: list[str]


class AiRulesFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rules: list[AiRuleSpec]


class AiFinding(BaseModel):
    rule_id: str
    lens: ReviewLens
    severity: Severity
    title: str
    node_id: str | None
    detail: str
    fix: list[dict[str, Any]] | None
    lessons: list[str]


class AiReview(BaseModel):
    findings: list[AiFinding]
    high: int
    medium: int
    low: int


class AiEvaluation(BaseModel):
    lens: str
    cost: AiEstimate
    context: list[ContextBudget]
    latency: LatencyBudget
    availability: AiAvailability
    review: AiReview


@lru_cache
def load_rules(path: Path) -> dict[str, AiRuleSpec]:
    file = AiRulesFile.model_validate(yaml.safe_load(path.read_text("utf-8")))
    specs = {spec.id: spec for spec in file.rules}
    if set(specs) != set(RULES):
        raise ValueError(f"rules and conditions differ: {sorted(set(specs) ^ set(RULES))}")
    return specs


def review(facts: Facts, raised: dict[str, Severity] | None = None) -> AiReview:
    specs = load_rules(facts.design.catalog.root / "rules" / "review.yaml")
    raised = raised or {}
    findings = [
        AiFinding(
            rule_id=spec.id,
            lens=spec.lens,
            severity=raised.get(spec.id, spec.severity),
            title=spec.title,
            node_id=node_id,
            detail=detail,
            fix=fix,
            lessons=spec.lessons,
        )
        for spec in specs.values()
        for node_id, detail, fix in RULES[spec.id](facts)
    ]
    findings.sort(key=lambda f: (_ORDER[f.severity], f.rule_id, f.node_id or ""))
    count = {level: sum(f.severity == level for f in findings) for level in _ORDER}
    return AiReview(findings=findings, **count)


def evaluate(
    design: Design, lens: LensData, raised: dict[str, Severity] | None = None
) -> AiEvaluation:
    """Cost, context, latency, availability and review together.

    Without a severity map, the design's own priority ranking decides what is raised.
    """
    if raised is None:
        from cloudforge.ai.priorities import severity_overrides

        raised = severity_overrides(design.catalog, design.ir.requirements.priorities)
    facts = Facts(
        design=design,
        lens=lens.info.lens,
        cost=estimate(design, lens),
        contexts=budgets(design, lens),
        latency=budget(design),
        availability=assess(design, lens),
    )
    return AiEvaluation(
        lens=lens.info.lens,
        cost=facts.cost,
        context=facts.contexts,
        latency=facts.latency,
        availability=facts.availability,
        review=review(facts, raised),
    )
