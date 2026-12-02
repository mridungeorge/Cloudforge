"""Snapshots of generated projects, one text file per design.

Only files that depend on the design are stored. Module files are copies of the catalog
templates, so the snapshot lists their names.
"""

from pathlib import Path

from cloudforge.catalog.loader import Catalog
from cloudforge.generate.aws import generate
from cloudforge.ir.models import ArchitectureIR

TESTS = Path(__file__).resolve().parents[2] / "tests"
DESIGNS = [*sorted((TESTS / "golden").glob("*.json")), *sorted((TESTS / "coverage").glob("*.json"))]
SNAPSHOTS = TESTS / "snapshots"


def render(design: Path, catalog: Catalog) -> str:
    ir = ArchitectureIR.model_validate_json(design.read_text("utf-8"))
    parts = []
    for name, text in generate(ir, catalog).items():
        copied = name.startswith("infra/modules/")
        parts.append(f"==> {name}\n" + ("" if copied else text))
    return "\n".join(parts)


def update(catalog: Catalog) -> None:
    SNAPSHOTS.mkdir(exist_ok=True)
    for design in DESIGNS:
        target = SNAPSHOTS / f"{design.stem}.txt"
        target.write_text(render(design, catalog), encoding="utf-8", newline="\n")
