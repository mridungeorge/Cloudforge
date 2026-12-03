"""Compliance control map (brief section 20): rules tagged to the control frameworks they help
with. The map never claims a design is compliant."""

import json
from pathlib import Path

from cloudforge.blueprint.document import Section, _review
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.review.controls import FRAMEWORKS_REQUIRED, load_controls
from cloudforge.review.engine import evaluate_design
from cloudforge.review.rules import RULES

GOLDEN = Path(__file__).parent / "golden"


def text(section: Section) -> str:
    return "\n".join(str(value) for _, value in section.blocks)


def design(compliance: list[str]) -> ArchitectureIR:
    data = json.loads((GOLDEN / "three_tier.json").read_text("utf-8"))
    data["requirements"]["compliance"] = compliance
    return ArchitectureIR.model_validate(data)


def test_the_map_covers_the_frameworks_the_brief_names(catalog: Catalog) -> None:
    controls = load_controls(catalog.root)
    assert set(controls.frameworks) >= FRAMEWORKS_REQUIRED
    used = {c.framework for tags in controls.rules.values() for c in tags}
    assert used >= FRAMEWORKS_REQUIRED


def test_every_tag_names_a_real_rule_and_framework(catalog: Catalog) -> None:
    controls = load_controls(catalog.root)
    assert set(controls.rules) <= set(RULES)
    for tags in controls.rules.values():
        assert tags and all(c.framework in controls.frameworks for c in tags)


def test_findings_carry_the_controls_they_help_with(catalog: Catalog) -> None:
    data = design(["privacy_act_au"]).model_dump(by_alias=True)
    data["nodes"] = [n for n in data["nodes"] if n["id"] != "backups"]
    data["edges"] = [e for e in data["edges"] if e["from"] != "backups"]
    ir = ArchitectureIR.model_validate(data)
    _, _, review = evaluate_design(ir, catalog, None)
    backups = next(f for f in review.findings if f.rule_id == "RE01")
    assert {c.framework for c in backups.controls} >= {"essential_eight", "iso_27001"}


def test_the_blueprint_lists_controls_only_for_frameworks_in_scope(catalog: Catalog) -> None:
    ir = design(["iso_27001", "hipaa"])
    _, _, review = evaluate_design(ir, catalog, None)
    shown = text(_review(ir, review, None, catalog))
    assert "ISO/IEC 27001" in shown and "Essential Eight" not in shown
    assert "does not show that the design complies" in shown
    assert "hipaa has no control map" in shown


def test_no_frameworks_means_no_compliance_text(catalog: Catalog) -> None:
    ir = design([])
    _, _, review = evaluate_design(ir, catalog, None)
    assert "complies" not in text(_review(ir, review, None, catalog))
