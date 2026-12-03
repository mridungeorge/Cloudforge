"""Bundle stamps and upgrade notes (brief sections 20 and 22). Covers FR-20."""

import json
from pathlib import Path

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.generate.bundle import build
from cloudforge.generate.stamp import STAMP, compare, load_upgrades, upgrade_notes
from cloudforge.ir.models import ArchitectureIR

GOLDEN = Path(__file__).parent / "golden"


def design(name: str) -> ArchitectureIR:
    return ArchitectureIR.model_validate_json((GOLDEN / f"{name}.json").read_text("utf-8"))


@pytest.mark.parametrize("cloud", ["aws", "azure", "gcp"])
def test_every_bundle_is_stamped(catalog: Catalog, cloud: str) -> None:
    files = build(cloud, design("three_tier"), catalog)
    stamp = json.loads(files[STAMP])
    assert stamp["catalog_version"] == catalog.version
    assert stamp["templates_version"] == catalog.version
    assert stamp["cloud"] == cloud
    assert set(stamp["files"]) == set(files) - {STAMP}
    assert all(h.startswith("sha256:") and len(h) == 71 for h in stamp["files"].values())


def test_stamps_are_deterministic(catalog: Catalog) -> None:
    first = build("aws", design("serverless_api"), catalog)[STAMP]
    assert first == build("aws", design("serverless_api"), catalog)[STAMP]


def test_every_catalog_version_has_upgrade_notes(catalog: Catalog) -> None:
    notes = load_upgrades(catalog.root)
    assert notes[-1].version == catalog.version
    versions = [n.version for n in notes]
    assert versions == sorted(versions, key=lambda v: tuple(map(int, v.split("."))))
    assert all(n.notes for n in notes)


def test_a_regenerated_bundle_shows_its_version_diff(catalog: Catalog) -> None:
    ir = design("three_tier")
    old = json.loads(build("aws", ir, catalog)[STAMP])
    old["catalog_version"] = old["templates_version"] = "0.14.0"
    first = sorted(old["files"])[0]
    old["files"][first] = "sha256:" + "0" * 64  # a file that changed since
    old["files"]["infra/gone.tf"] = "sha256:" + "1" * 64  # a file no longer generated
    del old["files"][sorted(old["files"])[-1]]  # a file new in this version
    new = json.loads(build("aws", ir, catalog)[STAMP])
    diff = compare(old, new, load_upgrades(catalog.root))
    assert (diff.from_version, diff.to_version) == ("0.14.0", catalog.version)

    def key(v: str) -> tuple[int, ...]:
        return tuple(int(part) for part in v.split("."))

    later = [n.version for n in load_upgrades(catalog.root) if key(n.version) > (0, 14, 0)]
    assert [n.version for n in diff.notes] == later and later[0] == "0.15.0"
    assert diff.changed == [first] and diff.removed == ["infra/gone.tf"]
    assert len(diff.added) == 1 and not diff.design_changed
    text = upgrade_notes(diff)
    assert "0.14.0" in text and catalog.version in text and "infra/gone.tf" in text


def test_a_changed_design_is_reported(catalog: Catalog) -> None:
    old = json.loads(build("aws", design("three_tier"), catalog)[STAMP])
    new = json.loads(build("aws", design("serverless_api"), catalog)[STAMP])
    diff = compare(old, new, load_upgrades(catalog.root))
    assert diff.design_changed and not diff.notes


def test_a_stamp_from_another_cloud_is_refused(catalog: Catalog) -> None:
    old = json.loads(build("azure", design("three_tier"), catalog)[STAMP])
    new = json.loads(build("aws", design("three_tier"), catalog)[STAMP])
    with pytest.raises(ValueError, match="cloud"):
        compare(old, new, load_upgrades(catalog.root))
