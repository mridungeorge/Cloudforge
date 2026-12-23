"""Snapshots of generated projects, one text file per design and cloud.

Only files that depend on the design are stored. Module files are copies of the catalog
templates, so the snapshot lists their names.
"""

from pathlib import Path

from cloudforge.catalog.loader import Catalog
from cloudforge.generate.bundle import build
from cloudforge.ir.models import ArchitectureIR

TESTS = Path(__file__).resolve().parents[2] / "tests"
GOLDEN = TESTS / "golden"
SNAPSHOTS = TESTS / "snapshots"
DESIGNS = [
    *sorted(GOLDEN.glob("*.json"), key=lambda p: p.parts),
    *sorted((TESTS / "coverage").glob("*.json"), key=lambda p: p.parts),
]
# Which designs each cloud can build. A cloud gains golden designs as its kinds land.
CASES = [("aws", path) for path in DESIGNS] + [
    (cloud, GOLDEN / f"{name}.json")
    for cloud in ("azure", "gcp")
    for name in ("serverless_api", "container_platform", "three_tier")
]
# Kinds the golden designs do not use, built for Azure.
CASES.append(("azure", TESTS / "azure" / "azure_extras.json"))
CASES.append(("gcp", TESTS / "gcp" / "gcp_extras.json"))
# The parts that plug in as a module of their own.
CASES += [(cloud, TESTS / "addons" / "addons.json") for cloud in ("aws", "azure", "gcp")]
# One design built as three environments: the sandbox checks every one of them.
CASES += [
    (cloud, TESTS / "environments" / "environments.json") for cloud in ("aws", "azure", "gcp")
]


def snapshot_name(cloud: str, design: Path) -> str:
    return design.stem if cloud == "aws" else f"{design.stem}.{cloud}"


def render(design: Path, catalog: Catalog, cloud: str = "aws") -> str:
    ir = ArchitectureIR.model_validate_json(design.read_text("utf-8"))
    parts = []
    for name, text in build(cloud, ir, catalog).items():
        # Copied files, and the HTML page and PDF that repeat the blueprint README, by name only.
        copied = name.startswith(
            (
                "infra/modules/",
                "config/roles/",
                "lab/stub/",
                "lab/lab.sh",
                "blueprint/index.html",
                "blueprint/blueprint.pdf",
                "cloudforge.json",
            )
        )
        parts.append(f"==> {name}\n" + ("" if copied else text))
    return "\n".join(parts)


def update(catalog: Catalog) -> None:
    SNAPSHOTS.mkdir(exist_ok=True)
    for cloud, design in CASES:
        target = SNAPSHOTS / f"{snapshot_name(cloud, design)}.txt"
        target.write_text(render(design, catalog, cloud), encoding="utf-8", newline="\n")
