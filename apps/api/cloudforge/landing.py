"""Figures for the public landing page, taken from the engines on a reference design.

The page reads apps/web/lib/landing-figures.json; `tasks.py snapshots` rewrites it and a test
fails when it falls behind the catalogue, so the page never shows a hand-typed number."""

import json
from typing import Any, Literal

from cloudforge.ai.catalog import load_ai_catalog
from cloudforge.ai.graph import Design
from cloudforge.ai.lenses import load_lens
from cloudforge.ai.library import load_ai_library
from cloudforge.ai.models import LENSES, AiIR
from cloudforge.ai.patterns import load_ai_patterns
from cloudforge.ai.priorities import load_ai_profiles
from cloudforge.ai.review import evaluate as evaluate_ai
from cloudforge.ai.review import load_rules
from cloudforge.catalog.loader import Catalog
from cloudforge.deps import ROOT
from cloudforge.engines_api import price_book
from cloudforge.ir.models import ArchitectureIR
from cloudforge.review.engine import evaluate_design

DESIGN = ROOT / "apps" / "api" / "tests" / "golden" / "three_tier.json"
AI_DESIGN = ROOT / "apps" / "api" / "tests" / "fixtures" / "ai" / "rag_chatbot.json"
FIGURES = ROOT / "apps" / "web" / "lib" / "landing-figures.json"
CLOUDS: tuple[Literal["aws", "azure", "gcp"], ...] = ("aws", "azure", "gcp")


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
        "ai": ai_figures(),
    }


def ai_figures() -> dict[str, Any]:
    """The AI section: catalog counts, and the sample design on the direct lens. The priced total
    leaves out parts with no list price, so the count of those parts goes with it."""
    catalog = load_ai_catalog(ROOT / "packages" / "catalog")
    ir = AiIR.model_validate_json(AI_DESIGN.read_text(encoding="utf-8"))
    direct = load_lens(catalog, "direct")
    found = evaluate_ai(Design(ir, catalog), direct)
    budget = ir.requirements.budget_monthly_usd
    return {
        "catalog_version": catalog.version,
        "kinds": len(catalog.kinds),
        "lenses": [load_lens(catalog, lens).info.title for lens in LENSES],
        "rules": len(load_rules(catalog.root / "rules" / "review.yaml")),
        "patterns": len(load_ai_patterns(catalog.root)),
        "profiles": len(load_ai_profiles(catalog)),
        "principles": len(load_ai_library(catalog)),
        "sample": {
            "design": AI_DESIGN.stem,
            "lens": direct.info.title,
            "parts": len(ir.nodes),
            "priced_monthly_usd": str(found.cost.monthly_usd),
            "complete": found.cost.complete,
            "unpriced": len(found.cost.unpriced),
            "budget_usd": str(budget) if budget is not None else None,
            "findings": {
                "high": found.review.high,
                "medium": found.review.medium,
                "low": found.review.low,
                "top": [
                    {"severity": f.severity, "title": f.title} for f in found.review.findings[:3]
                ],
            },
        },
    }


def write(catalog: Catalog) -> None:
    FIGURES.write_text(
        json.dumps(figures(catalog), indent=2) + "\n", encoding="utf-8", newline="\n"
    )


WEB_FIXTURE = ROOT / "apps" / "web" / "lib" / "fixtures" / "catalog.json"


def web_fixture(catalog: Catalog) -> str:
    """The catalogue as the web app receives it, for its unit tests."""
    body = {
        "version": catalog.version,
        "kinds": [k.model_dump(mode="json") for k in catalog.kinds.values()],
        "regions": {k: r.model_dump(mode="json") for k, r in catalog.regions.items()},
    }
    return json.dumps(body, separators=(",", ":")) + "\n"


def write_web_fixture(catalog: Catalog) -> None:
    WEB_FIXTURE.write_text(web_fixture(catalog), encoding="utf-8", newline="\n")
