"""Priority profiles: what a ranking changes in a design, and what blocks its export.

A profile can raise review severities and propose property changes. It can never lower a rule
or turn a protection off. Where two profiles want different values, the higher rank wins and
the trade-off is recorded as a decision.
"""

from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field

from cloudforge.catalog.loader import Catalog, CatalogError
from cloudforge.ir.models import ArchitectureIR, Node, PriorityProfile

Severity = Literal["high", "medium", "low"]
_STRATEGIES = ("backup_restore", "pilot_light", "warm_standby", "active_active")
_STATEFUL = ("sql_database", "nosql_database", "object_storage", "vm_single")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Change(_Model):
    kind: str
    set: dict[str, Any] = Field(default_factory=dict)
    at_least: dict[str, float] = Field(default_factory=dict)
    when_target_below: float | None = None


class Addition(_Model):
    kind: str
    name: str


class Profile(_Model):
    id: PriorityProfile
    title: str
    optimises_for: str
    guidance: str
    severity: dict[str, Severity] = Field(default_factory=dict)
    blockers: list[str] = Field(default_factory=list)
    zones_at_least: int | None = Field(default=None, ge=1, le=3)
    dr_strategy_at_least: str | None = None
    add_when_stateful: list[Addition] = Field(default_factory=list)
    changes: list[Change] = Field(default_factory=list)
    not_covered: list[str] = Field(default_factory=list)


class Plan(_Model):
    ops: list[dict[str, Any]]
    changes: list[str]
    not_covered: list[str]


@lru_cache
def _load(root: Path) -> dict[str, Profile]:
    profiles = {}
    for name in get_args(PriorityProfile):
        path = root / "profiles" / f"{name}.yaml"
        try:
            profile = Profile.model_validate(yaml.safe_load(path.read_text("utf-8")))
        except (OSError, ValueError, yaml.YAMLError) as error:
            raise CatalogError(f"{path.name}: {error}") from error
        if profile.id != name:
            raise CatalogError(f"{path.name}: file name does not match id '{profile.id}'")
        profiles[name] = profile
    return profiles


def load_profiles(catalog: Catalog) -> dict[str, Profile]:
    profiles = _load(catalog.root)
    for profile in profiles.values():
        for change in profile.changes:
            known = catalog.kinds[change.kind].props
            if unknown := (change.set.keys() | change.at_least.keys()) - known.keys():
                raise CatalogError(f"{profile.id}: {change.kind} has no {sorted(unknown)}")
    return profiles


def ranked(catalog: Catalog, ranking: Sequence[str]) -> list[Profile]:
    profiles = load_profiles(catalog)
    return [profiles[name] for name in ranking]


class _Wanted:
    """The value each target should take, and which profile decided it."""

    def __init__(self) -> None:
        self.values: dict[tuple[str, str], tuple[Any, Profile]] = {}
        self.overruled: list[tuple[str, str, Profile, Profile]] = []

    def put(self, node_id: str, prop: str, value: Any, profile: Profile, floor: bool) -> None:
        held = self.values.get((node_id, prop))
        if held is None:
            self.values[node_id, prop] = (value, profile)
        elif floor:  # two minimums agree: take the larger
            if value > held[0]:
                self.values[node_id, prop] = (value, held[1])
        elif held[0] != value:  # called in rank order, so the holder outranks
            self.overruled.append((node_id, prop, held[1], profile))


def _node_changes(
    ir: ArchitectureIR, catalog: Catalog, profiles: list[Profile]
) -> tuple[dict[str, dict[str, Any]], _Wanted]:
    wanted = _Wanted()
    target = ir.requirements.availability_target_pct
    for profile in profiles:
        for change in profile.changes:
            limit = change.when_target_below
            if limit is not None and (target is None or target >= limit):
                continue
            for node in (n for n in ir.nodes if n.kind == change.kind):
                current = catalog.resolve_props(node.kind, node.props)
                for prop, value in change.set.items():
                    wanted.put(node.id, prop, value, profile, floor=False)
                for prop, least in change.at_least.items():
                    if current[prop] < least:
                        cast = type(current[prop])
                        wanted.put(node.id, prop, cast(least), profile, floor=True)
    patches: dict[str, dict[str, Any]] = {}
    nodes: dict[str, Node] = {n.id: n for n in ir.nodes}
    for (node_id, prop), (value, _) in wanted.values.items():
        node = nodes[node_id]
        if catalog.resolve_props(node.kind, node.props)[prop] != value:
            patches.setdefault(node_id, {})[prop] = value
    return patches, wanted


def _placement(ir: ArchitectureIR, catalog: Catalog, profiles: list[Profile]) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    zones = max((p.zones_at_least or 0 for p in profiles), default=0)
    if zones > ir.placement.zones:
        patch["zones"] = zones
    strategies = [p.dr_strategy_at_least for p in profiles if p.dr_strategy_at_least]
    if strategies:
        strategy = max(strategies, key=_STRATEGIES.index)
        if _STRATEGIES.index(strategy) > _STRATEGIES.index(ir.placement.dr_strategy):
            primary = ir.placement.primary_region
            country = primary.split("_")[0]
            other = ir.placement.dr_region or next(
                (r for r in sorted(catalog.regions) if r != primary and r.startswith(country)),
                None,
            )
            if other:  # without a second region in the same country, residency decides
                patch |= {"dr_strategy": strategy, "dr_region": other}
    return patch


def plan(ir: ArchitectureIR, catalog: Catalog, ranking: Sequence[str]) -> Plan:
    """The operations that bring a design in line with a ranking."""
    profiles = ranked(catalog, ranking)
    names = {n.id: n.name for n in ir.nodes}
    ops: list[dict[str, Any]] = []
    changes: list[str] = []
    if list(ir.requirements.priorities) != list(ranking):
        ops.append({"op": "set_requirements", "patch": {"priorities": list(ranking)}})

    placement = _placement(ir, catalog, profiles)
    if placement:
        ops.append({"op": "set_placement", "patch": placement})
        for key, value in placement.items():
            before = getattr(ir.placement, key)
            changes.append(f"Placement: {key} {before} -> {value}")

    patches, wanted = _node_changes(ir, catalog, profiles)
    for node in ir.nodes:
        if patch := patches.get(node.id):
            ops.append({"op": "update_node", "id": node.id, "props": patch})
            current = catalog.resolve_props(node.kind, node.props)
            changes += [f"{node.name}: {k} {current[k]} -> {v}" for k, v in patch.items()]

    stateful = any(n.kind in _STATEFUL for n in ir.nodes)
    present = {n.kind for n in ir.nodes}
    for profile in profiles:
        for addition in profile.add_when_stateful:
            if stateful and addition.kind not in present:
                present.add(addition.kind)
                ops.append({"op": "add_node", "kind": addition.kind, "name": addition.name})
                changes.append(f"Add {addition.name}")

    recorded = {d.topic for d in ir.decisions}
    for node_id, prop, winner, loser in wanted.overruled:
        topic = f"{names[node_id]}: {prop}"[:200]
        if topic in recorded:
            continue
        recorded.add(topic)
        value = wanted.values[node_id, prop][0]
        ops.append(
            {
                "op": "record_decision",
                "topic": topic,
                "choice": f"{prop} = {value}",
                "why": f"{winner.title} is ranked above {loser.title}, which wanted otherwise.",
                "alternatives": [f"Rank {loser.title} higher"],
            }
        )

    notes = [note for profile in profiles for note in profile.not_covered]
    return Plan(ops=ops, changes=changes, not_covered=notes)


def severity_overrides(catalog: Catalog, ranking: Sequence[str]) -> dict[str, Severity]:
    order = {"low": 0, "medium": 1, "high": 2}
    result: dict[str, Severity] = {}
    for profile in ranked(catalog, ranking):
        for rule_id, severity in profile.severity.items():
            if rule_id not in result or order[severity] > order[result[rule_id]]:
                result[rule_id] = severity
    return result


def blockers(findings: list[Any], catalog: Catalog, ranking: Sequence[str]) -> list[Any]:
    """The review findings that stop an export under this ranking."""
    ids = {rule_id for profile in ranked(catalog, ranking) for rule_id in profile.blockers}
    return [f for f in findings if f.rule_id in ids]
