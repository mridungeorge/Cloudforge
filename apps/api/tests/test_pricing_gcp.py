"""Google Cloud pricing (brief section 10). Covers FR-07, FR-08 and NFR-07 (hand calculation).

The golden total was worked out line by line from Google's published unit prices for Sydney (the
frozen copy in fixtures/). It is not read back from the engine.
"""

import io
import json
import urllib.error
import urllib.request
from datetime import UTC, datetime
from decimal import Decimal
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.pricing import sync_gcp
from cloudforge.pricing.engine import estimate
from cloudforge.pricing.models import PriceBook, load_book

TESTS = Path(__file__).parent
D = Decimal
NOW = datetime(2026, 12, 23, tzinfo=UTC)


@pytest.fixture(scope="module")
def book() -> PriceBook:
    path = TESTS / "fixtures" / "prices_australia-southeast1.json"
    return PriceBook.model_validate_json(path.read_text("utf-8"))


def design(name: str) -> ArchitectureIR:
    return ArchitectureIR.model_validate_json(
        (TESTS / "golden" / f"{name}.json").read_text("utf-8")
    )


THREE_TIER = sum(
    [
        5 * D("0.25"),  # flow logs
        730 * D("0.025"),  # forwarding rules
        2 * 730 * D("0.0014") + 100 * D("0.045") + 730 * D("0.005"),  # NAT for two machines
        D("0.20") + D("0.40"),  # zone and 1M queries
        100 * D("0.11") + D("0.75"),  # CDN
        5 + 7 + D("0.75"),  # Cloud Armor
        100 * D("0.011"),  # load balancer data
        # Two e2-medium machines: one billed vCPU and 4 GiB each, with 30 GiB disks.
        2 * 730 * (D("0.03095064") + 4 * D("0.00414759")) + 2 * 30 * D("0.135"),
        # A regional PostgreSQL machine with 2 vCPU and 8 GiB, and 100 GiB of storage.
        730 * (2 * D("0.1115") + 8 * D("0.0189")) + 100 * D("0.459"),
        730 * D("0.114"),  # 1 GiB of Redis in the standard tier
        100 * D("0.023"),
        (500_000 - 5_000) * D("0.000005") + (500_000 - 50_000) * D("0.0000004"),
        200 * D("0.108"),  # database backups
        10 * D(365 - 30) / 30 * D("0.01"),  # logs kept past 30 days; the first 50 GiB are free
    ],
    D(0),
)


def test_the_three_tier_design_matches_a_hand_calculation(
    catalog: Catalog, book: PriceBook
) -> None:
    result = estimate(design("three_tier"), catalog, book)
    assert result.complete
    assert abs(result.totals.on_demand - THREE_TIER) < D("0.10")  # cents rounded on each line


@pytest.mark.parametrize("name", ["three_tier", "serverless_api", "container_platform"])
@pytest.mark.parametrize("region", ["australia-southeast1", "australia-southeast2"])
def test_every_golden_design_is_fully_priced(catalog: Catalog, name: str, region: str) -> None:
    stored = load_book(catalog.root, "gcp", region)
    assert stored is not None
    assert sync_gcp.missing(catalog.root, stored) == []
    result = estimate(design(name), catalog, stored)
    assert result.complete, result.unavailable
    for line in result.lines:
        assert line.source_url and line.source_url.startswith("https://cloud.google.com/skus")


def test_every_kind_has_a_recipe(catalog: Catalog) -> None:
    from cloudforge.pricing.engine import load_recipes

    priced = set(load_recipes(catalog.root, "gcp")["kinds"])
    assert set(catalog.kinds) - {"provider_service"} <= priced


def test_a_commitment_applies_to_whole_core_machines_only(
    catalog: Catalog, book: PriceBook
) -> None:
    ir = design("three_tier")
    shared = estimate(ir, catalog, book)
    assert shared.totals.on_demand == shared.totals.reserved_3y
    next(n for n in ir.nodes if n.id == "web").props["memory_gb"] = 8
    whole = estimate(ir, catalog, book)
    assert whole.totals.reserved_3y < whole.totals.reserved_1y < whole.totals.on_demand


def test_traffic_between_zones_is_charged_to_the_sender_only(
    catalog: Catalog, book: PriceBook
) -> None:
    ir = design("three_tier")
    next(e for e in ir.edges if e.from_ == "web" and e.to == "db").data_gb_month = 300
    line = next(x for x in estimate(ir, catalog, book).lines if x.id == "cross_zone")
    # Three zones: two thirds of the traffic leaves its zone.
    assert line.quantity == 200 and line.on_demand == D("2.00")


def item(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "skuId": "A-1",
        "description": "Thing in Sydney",
        "category": {"usageType": "OnDemand"},
        "serviceRegions": ["australia-southeast1"],
        "pricingInfo": [
            {
                "effectiveTime": "2026-12-22T08:00:00Z",
                "pricingExpression": {
                    "usageUnit": "GiBy.mo",
                    "tieredRates": [
                        {
                            "startUsageAmount": start,
                            "unitPrice": {"currencyCode": "USD", "units": units, "nanos": nanos},
                        }
                        for start, units, nanos in ((0, "0", 0), (10, "1", 250_000_000))
                    ],
                },
            }
        ],
    }
    return {**base, **over}


def found(*items: dict[str, Any], any_region: bool = False) -> list[Any]:
    return sync_gcp.extract(
        list(items),
        "Svc",
        "australia-southeast1",
        {"Thing": "Thing in {place}"},
        "Sydney",
        NOW,
        any_region,
    )


def test_sync_reads_units_and_nanos_and_keeps_only_the_named_price() -> None:
    skus = found(
        item(),
        item(skuId="A-2", description="Spot Thing in Sydney"),
        item(skuId="A-3", category={"usageType": "Preemptible"}),
        item(skuId="A-4", serviceRegions=["us-central1"]),
    )
    assert [s.sku_id for s in skus] == ["A-1"]
    assert [(t.start, t.usd) for t in skus[0].tiers] == [(D(0), D(0)), (D(10), D("1.25"))]
    assert skus[0].unit == "GiB-month"
    assert found(item(serviceRegions=["us-central1"]), any_region=True)


def test_two_matches_are_unavailable_not_guessed() -> None:
    skus = found(item(), item(skuId="A-2"))
    both = PriceBook(
        cloud="gcp", region="australia-southeast1", fetched_at=NOW, publications={}, skus=skus
    )
    assert both.find("Svc", "Thing") == {}


def test_the_key_stays_out_of_addresses_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "not-a-real-key"
    seen: list[urllib.request.Request] = []

    def refuse(request: urllib.request.Request, timeout: int) -> None:
        seen.append(request)
        body = io.BytesIO(json.dumps({"error": f"bad key {secret}"}).encode())
        raise urllib.error.HTTPError(request.full_url, 403, secret, Message(), body)

    monkeypatch.setenv(sync_gcp.KEY_NAME, secret)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    sync_gcp.fetch.cache_clear()
    with pytest.raises(sync_gcp.PriceKeyError) as error:
        sync_gcp.fetch("X")
    assert secret not in str(error.value) and "403" in str(error.value)
    assert len(seen) == 1 and secret not in seen[0].full_url  # a refusal is not tried again


def test_without_a_key_nothing_is_fetched(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(sync_gcp.KEY_NAME, raising=False)
    sync_gcp.fetch.cache_clear()
    with pytest.raises(sync_gcp.PriceKeyError, match=sync_gcp.KEY_NAME):
        sync_gcp.fetch("X")
