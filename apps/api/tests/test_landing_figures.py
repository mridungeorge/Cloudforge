"""The landing page shows engine output, never hand-typed numbers. Covers FR-05, FR-06 and the
rule that every figure has a source."""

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
