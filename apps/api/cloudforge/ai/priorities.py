"""AI priority profiles: what a ranking changes in a design, and what blocks its export (AFR-12).

Same rules as the cloud profiles: a profile can raise a review severity and propose property
changes. It can never lower a rule or weaken a protection. Where two profiles want different
values, the higher rank wins and the trade-off is recorded as a decision.
"""

from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any, get_args

import yaml
from pydantic import Field

from cloudforge.ai.catalog import AiCatalog
from cloudforge.ai.models import AiIR, AiPriority
from cloudforge.catalog.loader import CatalogError
from cloudforge.priorities import Change, Plan, Severity, _Model

_RANK = {"low": 0, "medium": 1, "high": 2}
# Values a profile or library entry may never set: each would weaken a protection.
WEAKENS: frozenset[tuple[str, Any]] = frozenset(
    {
        ("auth_required", False),
        ("injection_check", False),
        ("policy_check", False),
        ("pii_redaction", False),
        ("pii_check", False),
        ("grounding_check", False),
        ("strict_schema", False),
        ("access_filter", False),
        ("citations", False),
        ("ci_gate", False),
        ("holdout_eval", False),
        ("rate_limits", False),
        ("cost_tracking", False),
        ("network", True),
        ("public", True),
        ("store_prompt_bodies", True),
    }
)


class AiProfile(_Model):
    id: AiPriority
    title: str
    optimises_for: str
    guidance: str
    severity: dict[str, Severity] = Field(default_factory=dict)
    blockers: list[str] = Field(default_factory=list)
    changes: list[Change] = Field(default_factory=list)
    not_covered: list[str] = Field(default_factory=list)


def check_changes(owner: str, changes: Sequence[Change], catalog: AiCatalog) -> None:
    for change in changes:
        if change.kind not in catalog.kinds:
            raise CatalogError(f"{owner}: no kind {change.kind}")
        known = catalog.kinds[change.kind].props
        if unknown := (change.set.keys() | change.at_least.keys()) - known.keys():
            raise CatalogError(f"{owner}: {change.kind} has no {sorted(unknown)}")
        for prop, value in change.set.items():
            if (prop, value) in WEAKENS:
                raise CatalogError(f"{owner}: {prop} = {value} would weaken a protection")


@lru_cache
def _load(root: Path) -> dict[str, AiProfile]:
    from cloudforge.ai.review import load_rules

    rules = load_rules(root / "rules" / "review.yaml")
    profiles = {}
    for name in get_args(AiPriority):
        path = root / "profiles" / f"{name}.yaml"
        try:
            profile = AiProfile.model_validate(yaml.safe_load(path.read_text("utf-8")))
        except (OSError, ValueError, yaml.YAMLError) as error:
            raise CatalogError(f"{path.name}: {error}") from error
        if profile.id != name:
            raise CatalogError(f"{path.name}: file name does not match id '{profile.id}'")
        for rule_id, severity in profile.severity.items():
            if rule_id not in rules:
                raise CatalogError(f"{name}: no rule {rule_id}")
            if _RANK[severity] < _RANK[rules[rule_id].severity]:
                raise CatalogError(f"{name}: {rule_id} cannot be lowered to {severity}")
        if unknown := set(profile.blockers) - rules.keys():
            raise CatalogError(f"{name}: no rule {sorted(unknown)}")
        profiles[name] = profile
    return profiles


def load_ai_profiles(catalog: AiCatalog) -> dict[str, AiProfile]:
    profiles = _load(catalog.root)
    for profile in profiles.values():
        check_changes(profile.id, profile.changes, catalog)
    return profiles


def ranked(catalog: AiCatalog, ranking: Sequence[str]) -> list[AiProfile]:
    profiles = load_ai_profiles(catalog)
    return [profiles[name] for name in ranking]


def severity_overrides(catalog: AiCatalog, ranking: Sequence[str]) -> dict[str, Severity]:
    result: dict[str, Severity] = {}
    for profile in ranked(catalog, ranking):
        for rule_id, severity in profile.severity.items():
            if rule_id not in result or _RANK[severity] > _RANK[result[rule_id]]:
                result[rule_id] = severity
    return result


def blockers(findings: Sequence[Any], catalog: AiCatalog, ranking: Sequence[str]) -> list[Any]:
    """The review findings that stop an export under this ranking."""
    ids = {rule_id for profile in ranked(catalog, ranking) for rule_id in profile.blockers}
    return [f for f in findings if f.rule_id in ids]


def change_ops(
    ir: AiIR, catalog: AiCatalog, sources: Sequence[tuple[str, Sequence[Change]]]
) -> tuple[list[dict[str, Any]], list[str], list[tuple[str, str, Any, str, str]]]:
    """Update operations for the changes, in rank order.

    Returns the operations, a line per change, and each clash as
    (node name, property, value kept, title that won, title that lost).
    """
    wanted: dict[tuple[str, str], tuple[Any, str]] = {}
    clashes: list[tuple[str, str, Any, str, str]] = []
    names = {n.id: n.name for n in ir.nodes}
    for title, changes in sources:
        for change in changes:
            for node in (n for n in ir.nodes if n.kind == change.kind):
                current = catalog.resolve_props(node.kind, node.props)
                for prop, value in change.set.items():
                    held = wanted.setdefault((node.id, prop), (value, title))
                    if held[0] != value:
                        clashes.append((names[node.id], prop, held[0], held[1], title))
                for prop, least in change.at_least.items():
                    floor = type(current[prop])(least)
                    least_held = wanted.get((node.id, prop))
                    if current[prop] < floor and (least_held is None or least_held[0] < floor):
                        wanted[node.id, prop] = (floor, least_held[1] if least_held else title)
    ops: list[dict[str, Any]] = []
    lines: list[str] = []
    for node in ir.nodes:
        current = catalog.resolve_props(node.kind, node.props)
        patch = {
            prop: value
            for (node_id, prop), (value, _) in wanted.items()
            if node_id == node.id and current[prop] != value
        }
        if patch:
            ops.append({"op": "update_node", "id": node.id, "props": patch})
            lines += [f"{node.name}: {k} {current[k]} -> {v}" for k, v in patch.items()]
    return ops, lines, clashes


def plan(ir: AiIR, catalog: AiCatalog, ranking: Sequence[str]) -> Plan:
    """The operations that bring a design in line with a ranking."""
    profiles = ranked(catalog, ranking)
    ops: list[dict[str, Any]] = []
    if list(ir.requirements.priorities) != list(ranking):
        ops.append({"op": "set_requirements", "patch": {"priorities": list(ranking)}})
    updates, lines, clashes = change_ops(ir, catalog, [(p.title, p.changes) for p in profiles])
    ops += updates
    recorded = {d.topic for d in ir.decisions}
    for name, prop, value, winner, loser in clashes:
        topic = f"{name}: {prop}"[:200]
        if topic in recorded:
            continue
        recorded.add(topic)
        ops.append(
            {
                "op": "record_decision",
                "topic": topic,
                "choice": f"{prop} = {value}",
                "why": f"{winner} is ranked above {loser}, which wanted otherwise.",
                "alternatives": [f"Rank {loser} higher"],
            }
        )
    notes = [note for profile in profiles for note in profile.not_covered]
    return Plan(ops=ops, changes=lines, not_covered=notes)
