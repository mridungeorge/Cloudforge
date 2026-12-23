"""A scanner suppression needs a written reason in the IR (brief section 12)."""

import hashlib
import json
from pathlib import Path

import pytest
import yaml
from cloudforge.catalog.loader import Catalog
from cloudforge.generate.bundle import build
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.ops import OpError, OpList, apply_ops
from pydantic import ValidationError

GOLDEN = Path(__file__).parent / "golden"
REASON = "The bucket holds only public assets served by the CDN."


def design() -> ArchitectureIR:
    return ArchitectureIR.model_validate_json((GOLDEN / "three_tier.json").read_text("utf-8"))


def suppress(ir: ArchitectureIR, catalog: Catalog, check: str, reason: str = REASON):  # type: ignore[no-untyped-def]
    ops = [{"op": "suppress_check", "check": check, "reason": reason}]
    return apply_ops(ir, OpList.validate_python(ops), catalog)


def test_a_suppression_is_added_replaced_and_removed(catalog: Catalog) -> None:
    ir = suppress(design(), catalog, "CKV_AWS_18")
    ir = suppress(ir, catalog, "CKV_AWS_18", "A newer reason that explains the choice.")
    assert [(s.check, s.reason) for s in ir.suppressions] == [
        ("CKV_AWS_18", "A newer reason that explains the choice.")
    ]
    gone = OpList.validate_python([{"op": "unsuppress_check", "check": "CKV_AWS_18"}])
    assert apply_ops(ir, gone, catalog).suppressions == []
    with pytest.raises(OpError):
        apply_ops(design(), gone, catalog)


@pytest.mark.parametrize(
    ("check", "reason"),
    [
        ("CKV_AWS_18", "too short"),
        ("CKV_AWS_18", " " * 40),
        ("all", REASON),
        ("CKV_AWS_18\nskip-check: CKV_AWS_19", REASON),
    ],
)
def test_a_vague_or_unsafe_suppression_is_refused(
    catalog: Catalog, check: str, reason: str
) -> None:
    with pytest.raises((ValidationError, OpError)):
        suppress(design(), catalog, check, reason)


@pytest.mark.parametrize("cloud", ["aws", "azure", "gcp"])
def test_the_scanners_are_told_and_the_reason_is_written(catalog: Catalog, cloud: str) -> None:
    ir = suppress(design(), catalog, "CKV_AWS_18", "Reason line one.\nskip-check: [CKV_AWS_99]")
    ir = suppress(ir, catalog, "AWS-0089")  # the form Trivy prints
    files = build(cloud, ir, catalog)
    config = yaml.safe_load(files["infra/.checkov.yaml"])
    assert config["skip-check"] == ["CKV_AWS_18"]  # the reason cannot add checks
    ignored = files["infra/.trivyignore"].splitlines()
    assert [line for line in ignored if line and not line.startswith("#")] == ["AWS-0089"]
    assert f"# {REASON}" in ignored
    blueprint = files["blueprint/README.md"]
    assert "CKV_AWS_18" in blueprint and REASON in blueprint


def test_no_suppressions_leaves_the_bundle_as_before(catalog: Catalog) -> None:
    files = build("aws", design(), catalog)
    assert "infra/.trivyignore" not in files
    assert "skip-check" not in files["infra/.checkov.yaml"]
    digest = json.loads(files["cloudforge.json"])["design_digest"]
    before = design().model_dump_json(exclude={"suppressions", "environments", "landing_zone"})
    assert digest == "sha256:" + hashlib.sha256(before.encode()).hexdigest()
