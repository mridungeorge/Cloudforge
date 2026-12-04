"""The neutral region map (brief sections 4 and 20). Covers FR-07 and NFR-13."""

import json
from pathlib import Path

import pytest
from cloudforge.availability.engine import assess
from cloudforge.catalog.loader import Catalog
from cloudforge.engines_api import price_book
from cloudforge.generate.bundle import CLOUDS, build
from cloudforge.ir.models import ArchitectureIR

GOLDEN = Path(__file__).parent / "golden"


def design(region: str) -> ArchitectureIR:
    ir = ArchitectureIR.model_validate_json((GOLDEN / "three_tier.json").read_text("utf-8"))
    ir.placement.primary_region = region
    ir.placement.dr_region = None
    return ir


def test_australia_comes_first_and_every_key_names_its_country(catalog: Catalog) -> None:
    keys = list(catalog.regions)
    assert keys[:2] == ["au_east", "au_southeast"]
    assert len(keys) >= 15
    for key in keys:
        assert "_" in key, key  # the prefix is the country a DR region must share


def test_each_cloud_region_appears_once(catalog: Catalog) -> None:
    for cloud in ("aws", "azure", "gcp"):
        names = [getattr(r, cloud) for r in catalog.regions.values()]
        assert len(names) == len(set(names)), cloud


def test_only_priced_regions_have_price_books(catalog: Catalog) -> None:
    for key, region in catalog.regions.items():
        ir = design(key)
        has_book = price_book(ir, catalog, "aws") is not None
        assert has_book == region.priced, key


@pytest.mark.parametrize("region", ["jp_east", "us_east", "de_central"])
def test_an_unpriced_region_still_generates(catalog: Catalog, region: str) -> None:
    ir = design(region)
    for cloud in CLOUDS:
        files = build(cloud, ir, catalog)
        expected = getattr(catalog.regions[region], cloud)
        assert any(expected in text for text in files.values()), (cloud, region)


def test_no_multi_zone_figure_where_a_cloud_has_no_zones(catalog: Catalog) -> None:
    ir = design("au_southeast")
    assert "azure" in catalog.regions["au_southeast"].no_zones
    found = assess(ir, catalog, cloud="azure")
    assert found.composite_pct is None and found.meets_target is None
    assert any("no availability zones" in note for note in found.notes)
    assert assess(ir, catalog, cloud="aws").composite_pct is not None
    assert json.loads(found.model_dump_json())["cheapest_change"] is None
