"""Blueprint export (brief section 14). Covers FR-15."""

from decimal import Decimal
from pathlib import Path

import pytest
from cloudforge.blueprint import archify, document
from cloudforge.blueprint.bundle import AI_NOTE
from cloudforge.catalog.loader import Catalog
from cloudforge.engines_api import price_book
from cloudforge.generate.bundle import build
from cloudforge.ir.models import ArchitectureIR, Decision
from cloudforge.review.engine import evaluate_design

GOLDEN = Path(__file__).parent / "golden"
DESIGNS = sorted(p.stem for p in GOLDEN.glob("*.json"))


def design(name: str) -> ArchitectureIR:
    return ArchitectureIR.model_validate_json((GOLDEN / f"{name}.json").read_text("utf-8"))


@pytest.mark.parametrize("name", DESIGNS)
@pytest.mark.parametrize("cloud", ["aws", "azure", "gcp"])
def test_every_bundle_carries_a_ten_section_blueprint(
    catalog: Catalog, name: str, cloud: str
) -> None:
    files = build(cloud, design(name), catalog)
    readme = files["blueprint/README.md"]
    titles = [line[3:] for line in readme.splitlines() if line.startswith("## ")]
    assert [t.split(".")[0] for t in titles] == [str(i) for i in range(1, 11)]
    assert "<h2>10. Code bundle</h2>" in files["blueprint/index.html"]
    sources = [k for k in files if k.startswith("blueprint/diagrams/")]
    assert sources and all(k.endswith(".json") for k in sources)
    for source in sources:  # each diagram is linked from both documents
        page = source.removeprefix("blueprint/").replace(".json", ".html")
        assert f"({page})" in readme and f'href="{page}"' in files["blueprint/index.html"]
    assert f"catalog {catalog.version}" in readme


def test_figures_come_from_the_engines(catalog: Catalog) -> None:
    ir = design("three_tier")
    cost, availability, _ = evaluate_design(ir, catalog, price_book(ir, catalog, "aws"), "aws")
    assert cost is not None
    readme = build("aws", ir, catalog)["blueprint/README.md"]
    on_demand = cost.totals.on_demand.quantize(Decimal("0.01"))
    assert f"| On demand | USD {on_demand:,} |" in readme
    assert f"Composite availability {availability.composite_pct}%" in readme
    for line in cost.lines:  # every priced line names its source
        if line.source_url:
            assert line.source_url in readme


def test_a_region_without_prices_says_so(catalog: Catalog) -> None:
    ir = design("three_tier")
    ir.placement.primary_region = "sg_central"
    readme = build("gcp", ir, catalog)["blueprint/README.md"]
    cost = readme.split("## 6.")[1].split("## 7.")[0]
    assert "no price book for Google Cloud in this region" in cost
    assert "USD" not in cost
    # Google Cloud has SLA figures, so the availability section has them.
    availability = readme.split("## 7.")[1].split("## 8.")[0]
    assert "99.820%" in availability
    assert "SLA figures checked on 2026-12-05" in availability


def test_html_escapes_design_text(catalog: Catalog) -> None:
    ir = design("serverless_api")
    ir.project.name = "<script>alert(1)</script>"
    sections = document.build(ir, catalog, "aws", archify.diagrams(ir, catalog, "aws"), [])
    page = document.page(ir.project.name, sections, "stamp")
    assert "<script>alert" not in page and "&lt;script&gt;" in page


def test_accepted_risks_are_listed_with_their_reason(catalog: Catalog) -> None:
    ir = design("serverless_api")
    ir.decisions.append(
        Decision(id="risk1", topic="Accepted risk: one region", choice="Stay in one region",
                 why="Recovery from backups meets the RTO.")
    )  # fmt: skip
    readme = build("aws", ir, catalog)["blueprint/README.md"]
    assert "Accepted risk: one region: Recovery from backups meets the RTO." in readme


def test_written_introductions_are_labelled_and_optional(catalog: Catalog) -> None:
    ir = design("three_tier")
    plain = build("aws", ir, catalog)["blueprint/README.md"]
    seen: list[str] = []

    def narrator(sections: list[document.Section]) -> dict[str, str]:
        seen.extend(s.title for s in sections)
        return {sections[0].title: "This system serves a web shop."}

    readme = build("aws", ir, catalog, narrator)["blueprint/README.md"]
    assert len(seen) == 10
    assert f"{AI_NOTE} This system serves a web shop." in readme
    assert AI_NOTE not in plain


def test_an_unknown_availability_gives_no_downtime_figure(catalog: Catalog) -> None:
    folder = Path(__file__).resolve().parents[3] / "docs" / "architecture"
    ir = ArchitectureIR.model_validate_json((folder / "self-design.json").read_text("utf-8"))
    sections = document.build(ir, catalog, "gcp", archify.diagrams(ir, catalog, "gcp"), [])
    text = document.markdown("t", sections, "")
    assert "Composite availability unknown against a target of 99.0%" in text
    assert "None minutes" not in text
