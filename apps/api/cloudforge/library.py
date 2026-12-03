"""Principles library (brief section 13): entries a user can read and apply in one click.

Applying an entry uses the same kinds of change as the priority profiles: placement floors,
property changes and missing components. It never turns a protection off. Every application
is recorded as a decision, so entries the design model cannot express still leave a record.
"""

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from cloudforge.catalog.loader import Catalog, CatalogError
from cloudforge.ir.models import ArchitectureIR
from cloudforge.priorities import Addition, Change, Plan

Group = Literal["availability", "resilience", "data", "recovery", "security", "operations", "cost"]
Level = Literal["low", "medium", "high"]
_STRATEGIES = ("backup_restore", "pilot_light", "warm_standby", "active_active")
ALLOWED_LINK_HOSTS = ("https://docs.aws.amazon.com/", "https://learn.microsoft.com/",
                      "https://cloud.google.com/")  # fmt: skip


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Link(_Model):
    title: str
    url: str


class Impact(_Model):
    cost: Level
    complexity: Level
    note: str


class Applies(_Model):
    zones_at_least: int | None = Field(default=None, ge=1, le=3)
    dr_strategy_at_least: Literal["pilot_light", "warm_standby", "active_active"] | None = None
    changes: list[Change] = Field(default_factory=list)
    add: list[Addition] = Field(default_factory=list)


class Clouds(_Model):
    aws: str
    azure: str
    gcp: str


class Entry(_Model):
    id: str
    title: str
    group: Group
    problem: str
    avoid_when: str
    impact: Impact
    applies: Applies | None = None
    in_practice: str = ""
    clouds: Clouds
    links: list[Link] = Field(min_length=1)


@lru_cache
def _load(root: Path) -> tuple[Entry, ...]:
    path = root / "library" / "principles.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        entries = tuple(Entry.model_validate(e) for e in data["entries"])
    except (OSError, ValueError, KeyError, yaml.YAMLError) as error:
        raise CatalogError(f"{path.name}: {error}") from error
    return entries


def load_library(catalog: Catalog) -> dict[str, Entry]:
    entries = _load(catalog.root)
    found: dict[str, Entry] = {}
    for entry in entries:
        if entry.id in found:
            raise CatalogError(f"principles.yaml: {entry.id} appears twice")
        for link in entry.links:
            if not link.url.startswith(ALLOWED_LINK_HOSTS):
                raise CatalogError(f"{entry.id}: link {link.url} is not a provider framework page")
        if not entry.applies and not entry.in_practice:
            raise CatalogError(f"{entry.id}: say what to do in practice when nothing is applied")
        if entry.applies:
            for change in entry.applies.changes:
                kind = catalog.kinds.get(change.kind)
                if kind is None:
                    raise CatalogError(f"{entry.id}: no kind {change.kind}")
                if unknown := (change.set.keys() | change.at_least.keys()) - kind.props.keys():
                    raise CatalogError(f"{entry.id}: {change.kind} has no {sorted(unknown)}")
            for addition in entry.applies.add:
                if addition.kind not in catalog.kinds:
                    raise CatalogError(f"{entry.id}: no kind {addition.kind}")
        found[entry.id] = entry
    return found


def _parent(ir: ArchitectureIR, catalog: Catalog, kind: str) -> str | None:
    """Where a new component goes: a data subnet for data kinds, else a private one."""
    allowed = catalog.kinds[kind].allowed_parents
    candidates = [n for n in ir.nodes if n.kind in allowed]
    if not candidates:
        return None
    wanted = "data" if catalog.kinds[kind].group == "data" else "private"

    def rank(node: Any) -> int:
        tier = catalog.resolve_props(node.kind, node.props).get("tier")
        return 0 if tier == wanted else 1 if tier in ("private", "data") else 2

    return str(min(candidates, key=rank).id)


def plan_entry(ir: ArchitectureIR, catalog: Catalog, entry: Entry) -> Plan:
    """The operations that apply one entry to a design, ending with a recorded decision."""
    ops: list[dict[str, Any]] = []
    changes: list[str] = []
    applies = entry.applies or Applies()

    placement: dict[str, Any] = {}
    if applies.zones_at_least and applies.zones_at_least > ir.placement.zones:
        placement["zones"] = applies.zones_at_least
    wanted = applies.dr_strategy_at_least
    if wanted and _STRATEGIES.index(wanted) > _STRATEGIES.index(ir.placement.dr_strategy):
        primary = ir.placement.primary_region
        country = primary.split("_")[0]
        other = ir.placement.dr_region or next(
            (r for r in sorted(catalog.regions) if r != primary and r.split("_")[0] == country),
            None,
        )
        if other:
            placement |= {"dr_strategy": wanted, "dr_region": other}
    if placement:
        ops.append({"op": "set_placement", "patch": placement})
        changes += [
            f"Placement: {k} {getattr(ir.placement, k)} -> {v}" for k, v in placement.items()
        ]

    not_covered = [entry.in_practice] if entry.in_practice else []
    present = {n.kind for n in ir.nodes}
    for addition in applies.add:
        if addition.kind in present:
            continue
        present.add(addition.kind)
        op: dict[str, Any] = {"op": "add_node", "kind": addition.kind, "name": addition.name}
        kind = catalog.kinds[addition.kind]
        if not kind.allow_root:
            parent = _parent(ir, catalog, addition.kind)
            if parent is None:
                not_covered.append(f"Add {addition.name}: the design has no place for it yet.")
                continue
            op["parent"] = parent
        ops.append(op)
        changes.append(f"Add {addition.name}")

    for node in ir.nodes:
        current = catalog.resolve_props(node.kind, node.props)
        patch: dict[str, Any] = {}
        for change in (c for c in applies.changes if c.kind == node.kind):
            for prop, value in change.set.items():
                if current[prop] != value:
                    patch[prop] = value
            for prop, least in change.at_least.items():
                if current[prop] < least:
                    patch[prop] = type(current[prop])(least)
        if patch:
            ops.append({"op": "update_node", "id": node.id, "props": patch})
            changes += [f"{node.name}: {k} {current[k]} -> {v}" for k, v in patch.items()]

    topic = f"Principle: {entry.title}"[:200]
    if topic not in {d.topic for d in ir.decisions}:
        ops.append(
            {
                "op": "record_decision",
                "topic": topic,
                "choice": f"Adopt {entry.title.lower()}"[:200],
                "why": entry.problem,
                "alternatives": [f"Not adopted: {entry.avoid_when}"[:200]],
            }
        )
    return Plan(ops=ops, changes=changes, not_covered=not_covered)
