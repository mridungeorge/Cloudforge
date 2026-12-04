"""Figures for the public landing page, taken from the engines on a reference design.

The page reads apps/web/lib/landing-figures.json; `tasks.py snapshots` rewrites it and a test
fails when it falls behind the catalogue, so the page never shows a hand-typed number."""

import json
from typing import Any, Literal

from cloudforge.catalog.loader import Catalog
from cloudforge.deps import ROOT
from cloudforge.engines_api import price_book
from cloudforge.ir.models import ArchitectureIR
from cloudforge.review.engine import evaluate_design

DESIGN = ROOT / "apps" / "api" / "tests" / "golden" / "three_tier.json"
FIGURES = ROOT / "apps" / "web" / "lib" / "landing-figures.json"
# Google Cloud has no price book yet; the page shows it as pending until it does.
CLOUDS: tuple[Literal["aws", "azure"], ...] = ("aws", "azure")


def figures(catalog: Catalog) -> dict[str, Any]:
    ir = ArchitectureIR.model_validate_json(DESIGN.read_text(encoding="utf-8"))
    clouds: dict[str, Any] = {}
    review = None
    fetched = None
    for cloud in CLOUDS:
        estimate, availability, cloud_review = evaluate_design(
            ir, catalog, price_book(ir, catalog, cloud), cloud
        )
        if estimate is None or not estimate.complete or not (estimate.low and estimate.high):
            continue
        review = review or cloud_review
        fetched = fetched or estimate.prices_fetched_at
        clouds[cloud] = {
            "region": estimate.region,
            "on_demand": str(estimate.totals.on_demand),
            "reserved_3y": str(estimate.totals.reserved_3y),
            "low": str(estimate.low.on_demand),
            "high": str(estimate.high.on_demand),
            "availability_pct": str(availability.composite_pct),
            "meets_target": availability.meets_target,
        }
    assert review is not None, "no cloud could price the reference design"
    severities = [f.severity for f in review.findings]
    return {
        "design": DESIGN.stem,
        "catalog_version": catalog.version,
        "currency": "USD",
        "prices_fetched": fetched.date().isoformat() if fetched else None,
        "parts": len(ir.nodes),
        "target_pct": str(ir.requirements.availability_target_pct),
        "clouds": clouds,
        "findings": {
            "high": severities.count("high"),
            "medium": severities.count("medium"),
            "low": severities.count("low"),
            "top": [{"severity": f.severity, "title": f.title} for f in review.findings[:3]],
        },
    }


def write(catalog: Catalog) -> None:
    FIGURES.write_text(
        json.dumps(figures(catalog), indent=2) + "\n", encoding="utf-8", newline="\n"
    )
