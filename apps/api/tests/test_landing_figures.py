"""The landing page shows engine output, never hand-typed numbers. Covers FR-08 and the rule that
every figure has a source."""

import json

from cloudforge.catalog.loader import Catalog
from cloudforge.landing import FIGURES, figures


def test_the_committed_figures_match_the_engines(catalog: Catalog) -> None:
    expected = figures(catalog)
    committed = json.loads(FIGURES.read_text(encoding="utf-8"))
    assert committed == expected, "landing figures are stale: run `python tasks.py snapshots`"


def test_the_figures_carry_their_sources(catalog: Catalog) -> None:
    data = figures(catalog)
    assert data["catalog_version"] == catalog.version
    assert data["currency"] == "USD"
    assert data["parts"] == 16
    aws = data["clouds"]["aws"]
    assert aws["region"] == "ap-southeast-2"
    low, mid, high = (float(aws[k]) for k in ("low", "on_demand", "high"))
    assert low <= mid <= high
    assert float(aws["reserved_3y"]) < mid
    counts = data["findings"]
    assert sum(counts[s] for s in ("high", "medium", "low")) >= len(counts["top"]) > 0
    # Prices are strings so no float rounding reaches the page.
    assert all(isinstance(aws[k], str) for k in ("low", "on_demand", "high", "availability_pct"))


def test_the_ai_figures_come_from_the_ai_catalog_and_engines(catalog: Catalog) -> None:
    """The landing page's AI section (AFR-05): counts read from the catalog, and a sample cost
    that says which parts have no list price instead of hiding them in a total."""
    ai = figures(catalog)["ai"]
    assert ai["catalog_version"] == catalog.version
    assert ai["kinds"] == 26 and ai["rules"] == 55 and ai["patterns"] == 8 and ai["profiles"] == 6
    assert ai["principles"] >= 30
    assert ai["lenses"] == ["Claude API", "AWS", "Azure", "Google Cloud"]
    sample = ai["sample"]
    assert sample["lens"] == "Claude API" and sample["parts"] == 13
    assert sample["unpriced"] > 0 and sample["complete"] is False
    assert float(sample["priced_monthly_usd"]) > float(sample["budget_usd"])
    counts = sample["findings"]
    assert sum(counts[s] for s in ("high", "medium", "low")) >= len(counts["top"]) > 0
    assert all(isinstance(sample[k], str) for k in ("priced_monthly_usd", "budget_usd"))


def test_the_web_catalogue_fixture_is_current(catalog: Catalog) -> None:
    from cloudforge.landing import WEB_FIXTURE, web_fixture

    assert WEB_FIXTURE.read_text("utf-8") == web_fixture(catalog), "run: python tasks.py snapshots"
