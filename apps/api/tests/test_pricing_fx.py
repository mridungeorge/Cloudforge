"""Totals in AUD, only with a dated rate from a named source (brief section 10, FR-08)."""

import shutil
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from cloudforge.catalog.loader import Catalog, load_catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.pricing.engine import estimate
from cloudforge.pricing.fx import FxError, convert, load_fx, parse_ecb, write_fx
from cloudforge.pricing.models import PriceBook

TESTS = Path(__file__).parent
# Made-up round figures in the shape of the central bank's daily file; not real rates.
XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01"
  xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
  <Cube><Cube time="2026-01-02">
    <Cube currency="USD" rate="1.2000"/>
    <Cube currency="AUD" rate="1.8000"/>
  </Cube></Cube>
</gesmes:Envelope>"""


def test_the_cross_rate_comes_from_the_two_euro_rates() -> None:
    found = parse_ecb(XML)
    assert found.rates["AUD"] == D("1.50000000")
    assert found.rate_date == date(2026, 1, 2)
    assert "European Central Bank" in found.source and found.source_url.startswith("https://")


@pytest.mark.parametrize(
    "body",
    [
        b"<html>not the file</html>",
        XML.replace(b'currency="AUD"', b'currency="NZD"'),
        XML.replace(b'rate="1.8000"', b'rate="0"'),
        b'<!DOCTYPE x [<!ENTITY a "b">]>' + XML,
    ],
)
def test_anything_else_is_refused(body: bytes) -> None:
    with pytest.raises(FxError):
        parse_ecb(body)


def design() -> ArchitectureIR:
    return ArchitectureIR.model_validate_json(
        (TESTS / "golden" / "three_tier.json").read_text("utf-8")
    )


def book() -> PriceBook:
    path = TESTS / "fixtures" / "prices_australiaeast.json"
    return PriceBook.model_validate_json(path.read_text("utf-8"))


@pytest.fixture
def with_rate(tmp_path: Path, catalog: Catalog) -> Catalog:
    root = tmp_path / "catalog"
    shutil.copytree(catalog.root, root, ignore=shutil.ignore_patterns("fx"))
    write_fx(root, parse_ecb(XML))
    return load_catalog(root)


def test_no_rate_file_means_no_converted_figures(tmp_path: Path, catalog: Catalog) -> None:
    root = tmp_path / "catalog"
    shutil.copytree(catalog.root, root, ignore=shutil.ignore_patterns("fx"))
    assert load_fx(root) is None
    assert estimate(design(), load_catalog(root), book()).fx is None


def test_totals_are_converted_with_the_rate_and_its_date(with_rate: Catalog) -> None:
    found = estimate(design(), with_rate, book())
    assert found.currency == "USD" and found.fx is not None
    assert found.fx.currency == "AUD" and found.fx.rate_date == date(2026, 1, 2)
    assert found.fx.totals.on_demand == convert(found.totals.on_demand, D("1.5"))
    assert found.low and found.high and found.fx.low and found.fx.high
    assert found.fx.high.on_demand == convert(found.high.on_demand, D("1.5"))
    assert found.fx.stale  # the made-up rate is dated long ago


def test_cents_round_half_up() -> None:
    assert convert(D("10.01"), D("1.5")) == D("15.02")
