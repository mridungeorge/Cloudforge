"""Bundle stamps and upgrade notes (FR-20).

Every bundle carries ``cloudforge.json``: the catalog and template versions it was built from
(they share one number), the design's hash and a hash of every generated file. Comparing an older
stamp with a fresh one lists the catalog's upgrade notes in between and the files that changed.
"""

import hashlib
import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict

from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR

STAMP = "cloudforge.json"
FORMAT = 1


class Note(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str
    notes: list[str]
    action: str | None = None  # what someone holding an older bundle should do


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


@lru_cache
def load_upgrades(root: Path) -> list[Note]:
    raw = yaml.safe_load((root / "upgrades.yaml").read_text(encoding="utf-8"))
    notes = [Note.model_validate(item) for item in raw]
    return sorted(notes, key=lambda n: _key(n.version))


def _sha(text: str) -> str:
    # Prefixed like an OCI digest: a bare hex string next to a path such as ".../secrets/main.tf"
    # matches the secret scanner's generic rule.
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


_OPTIONAL = ("suppressions", "environments", "landing_zone")


def stamp(ir: ArchitectureIR, catalog: Catalog, cloud: str, files: dict[str, str]) -> str:
    body = {
        "format": FORMAT,
        "generator": "CloudForge",
        "catalog_version": catalog.version,
        "templates_version": catalog.version,
        "cloud": cloud,
        "project": ir.project.name,
        # A setting left alone is left out, so designs saved before it existed keep their digest.
        "design_digest": _sha(
            ir.model_dump_json(
                exclude={
                    k
                    for k in ("suppressions", "environments", "landing_zone")
                    if not getattr(ir, k)
                }
            )
        ),
        "files": {name: _sha(files[name]) for name in sorted(files)},
    }
    return json.dumps(body, indent=2) + "\n"


@dataclass
class Diff:
    from_version: str
    to_version: str
    notes: list[Note] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    design_changed: bool = False


def compare(old: dict[str, Any], new: dict[str, Any], upgrades: list[Note]) -> Diff:
    """What changed between an older bundle's stamp and a fresh one."""
    for required in ("catalog_version", "cloud", "files"):
        if required not in old:
            raise ValueError(f"the older stamp has no {required}; is it a {STAMP} file?")
    if old["cloud"] != new["cloud"]:
        raise ValueError(f"the older bundle is for cloud {old['cloud']}, not {new['cloud']}")
    try:
        start, end = _key(str(old["catalog_version"])), _key(new["catalog_version"])
    except ValueError as error:
        raise ValueError("the older stamp's catalog version is not a version number") from error
    before, after = dict(old["files"]), dict(new["files"])
    return Diff(
        from_version=str(old["catalog_version"]),
        to_version=new["catalog_version"],
        notes=[n for n in upgrades if start < _key(n.version) <= end],
        added=sorted(set(after) - set(before)),
        removed=sorted(set(before) - set(after)),
        changed=sorted(k for k in set(before) & set(after) if before[k] != after[k]),
        design_changed=old.get("design_digest") != new["design_digest"],
    )


def upgrade_notes(diff: Diff) -> str:
    """Markdown for people upgrading a bundle they already applied."""
    out = [f"# Upgrade from catalog {diff.from_version} to {diff.to_version}", ""]
    if diff.design_changed:
        out += ["The design itself changed since the older bundle, so some differences below "
                "come from your edits rather than from CloudForge.", ""]  # fmt: skip
    if diff.notes:
        out += ["## What changed in CloudForge", ""]
        for note in diff.notes:
            out += [f"### {note.version}", "", *(f"- {n}" for n in note.notes), ""]
            if note.action:
                out += [f"Action: {note.action}", ""]
    elif diff.from_version == diff.to_version:
        out += ["Both bundles come from the same catalog version.", ""]
    for title, names in (
        ("Files added", diff.added),
        ("Files removed", diff.removed),
        ("Files changed", diff.changed),
    ):
        if names:
            out += [f"## {title}", "", *(f"- `{n}`" for n in names), ""]
    if not (diff.added or diff.removed or diff.changed):
        out += ["No generated file changed.", ""]
    out += ["Run `terraform plan` against your environment and read it before applying.", ""]
    return "\n".join(out)
