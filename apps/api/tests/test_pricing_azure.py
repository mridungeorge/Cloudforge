"""Azure pricing (brief section 10). Covers FR-07, FR-08 and NFR-07 (hand calculation).

The golden totals were worked out line by line from Azure's published retail unit prices for
australiaeast (the frozen copy in fixtures/). They are not read back from the engine.
"""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.pricing.engine import Estimate, estimate
from cloudforge.pricing.models import PriceBook
from cloudforge.pricing.sync_azure import extract

TESTS = Path(__file__).parent
D = Decimal


@pytest.fixture(scope="module")
def book() -> PriceBook:
    path = TESTS / "fixtures" / "prices_australiaeast.json"
    return PriceBook.model_validate_json(path.read_text("utf-8"))


def design(name: str) -> ArchitectureIR:
    return ArchitectureIR.model_validate_json(
        (TESTS / "golden" / f"{name}.json").read_text("utf-8")
    )


def run(name: str, catalog: Catalog, book: PriceBook) -> Estimate:
    return estimate(design(name), catalog, book)


# Five GB-months of retention are not charged for the first 31 days.
MONITORING = 5 * D("3.34") + D("16.70")
FLOW_LOGS = 5 * D("0.02")
NAT = 730 * D("0.045") + 100 * D("0.045") + 730 * D("0.005")
# Three zones reserve three instances of ten capacity units each.
GATEWAY = 730 * D("0.522") + 30 * 730 * D("0.0144") + 730 * D("0.005")

HAND = {
    "three_tier": sum(
        [
            FLOW_LOGS,
            NAT,
            D("0.50") + D("0.40"),  # zone and 1M queries
            D("330") + 100 * D("0.112") + 100 * D("0.0173"),  # Front Door Premium, zone 4
            GATEWAY,
            1460 * D("0.0528") + 2 * D("5.28"),  # two B2s and their P4 disks
            2920 * D("0.122"),  # two vCores, primary and standby
            D("35.33"),  # 128 GB twice
            D("0.50"),  # database private DNS zone
            D("19.00"),  # 200 GB backup storage
            1460 * D("0.040") + D("7.30") + D("0.50"),  # two cache nodes, endpoint, zone
            D("2.50") + D("3.44") + D("0.22"),  # 100 GB ZRS and its operations
            MONITORING,
        ]
    ),
    "serverless_api": sum(
        [
            D("0"),  # first million API calls are free
            # Two functions bill one second each: 1,000,000 GB-s less 100,000 free.
            900000 * D("0.000037"),
            D("0.70"),  # 2M executions less 250,000 free
            D("5.99"),  # 10M reads at 1 RU and 2M writes at 5.5 RU
            D("2.88"),  # 10 GB of table storage
            D("2.30"),  # 30-day continuous backup
            D("10.00"),  # Service Bus base
            D("0.03"),  # Key Vault operations
            MONITORING,
        ]
    ),
    "container_platform": sum(
        [
            FLOW_LOGS,
            NAT,
            GATEWAY,
            D("178.70") + D("42.05"),  # two replicas of 1 vCPU and 2 GiB
            D("0.50"),  # Container Apps private DNS zone
            4 * 730 * D("0.1175"),  # MySQL, two vCores, primary and standby
            200 * D("0.138"),  # 100 GB twice
            D("0.50"),
            D("10.00"),  # one Service Bus namespace for the topic and the queue
            D("0.03"),  # key operations
            MONITORING,
        ]
    ),
}


@pytest.mark.parametrize("name", sorted(HAND))
def test_golden_design_matches_the_hand_checked_total(
    catalog: Catalog, book: PriceBook, name: str
) -> None:
    result = run(name, catalog, book)
    assert result.cloud == "azure"
    assert result.complete, result.unavailable
    assert abs(result.totals.on_demand - HAND[name]) <= D("0.10"), (
        result.totals.on_demand,
        HAND[name],
        [(line.node_id, line.id, line.on_demand) for line in result.lines],
    )


@pytest.mark.parametrize("name", sorted(HAND))
def test_every_priced_line_has_a_source(catalog: Catalog, book: PriceBook, name: str) -> None:
    for line in run(name, catalog, book).lines:
        assert line.sku_id, line
        assert line.source_url and line.source_url.startswith("https://prices.azure.com/")
        assert line.fetched_at


def test_commitments_only_lower_the_lines_that_have_them(catalog: Catalog, book: PriceBook) -> None:
    result = run("three_tier", catalog, book)
    assert result.totals.reserved_3y < result.totals.reserved_1y < result.totals.on_demand
    lines = {(line.node_id, line.id): line for line in result.lines}
    database = lines[("db", "compute")]
    assert database.commitment
    assert set(database.commitment_sku_ids) == {"reserved_1y", "reserved_3y"}
    # Azure sells no reservation for B2s, so on demand carries into both columns.
    web = lines[("web", "instances")]
    assert not web.commitment and web.reserved_3y == web.on_demand


def test_unconfirmed_billing_rules_are_stated_on_the_line(
    catalog: Catalog, book: PriceBook
) -> None:
    lines = {(x.node_id, x.id): x for x in run("three_tier", catalog, book).lines}
    assert "standby assumed billed" in lines[("db", "compute")].label
    assert "both nodes assumed billed" in lines[("cache", "nodes")].label


def test_assumptions_cite_the_pages_they_rest_on(catalog: Catalog, book: PriceBook) -> None:
    text = " ".join(run("serverless_api", catalog, book).assumptions)
    assert "1,000 ms" in text and "learn.microsoft.com" in text


def test_a_missing_price_is_reported_not_guessed(catalog: Catalog, book: PriceBook) -> None:
    empty = book.model_copy(update={"skus": []})
    result = run("serverless_api", catalog, empty)
    assert not result.complete and result.totals.on_demand == 0
    assert all(line.status == "price_unavailable" for line in result.lines)


def test_an_unknown_size_override_is_unpriced(catalog: Catalog, book: PriceBook) -> None:
    ir = design("three_tier")
    web = next(n for n in ir.nodes if n.id == "web")
    web.overrides.azure["instance_type"] = "Standard_M128s"
    result = estimate(ir, catalog, book)
    assert not result.complete and any(x.startswith("web:") for x in result.unavailable)


def item(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "type": "Consumption",
        "meterId": "m1",
        "skuId": "s1",
        "productName": "P",
        "skuName": "S",
        "meterName": "M",
        "armSkuName": "A",
        "unitOfMeasure": "1 Hour",
        "retailPrice": 0.5,
        "tierMinimumUnits": 0.0,
        "effectiveStartDate": "2026-01-01T00:00:00Z",
        "currencyCode": "USD",
    }
    return {**base, **over}


def test_sync_groups_tiers_and_turns_reservations_into_hourly_rates() -> None:
    rows = [
        item(),
        item(tierMinimumUnits=100.0, retailPrice=0.4),
        item(retailPrice=0.9, effectiveStartDate="2024-01-01T00:00:00Z"),  # superseded
        item(type="Reservation", reservationTerm="1 Year", retailPrice=876.0, skuId="s2"),
        item(type="DevTestConsumption", retailPrice=0.1),
        item(meterName="Other"),
    ]
    now = datetime(2026, 12, 3, tzinfo=UTC)
    skus = extract(
        rows,
        "Svc",
        "australiaeast",
        "region",
        r"P \| S \| M \| A \| 1 Hour",
        "https://prices.azure.com/x",
        now,
    )
    by_type = {s.price_type: s for s in skus}
    assert set(by_type) == {"on_demand", "reserved_1y"}
    assert [(t.start, t.usd) for t in by_type["on_demand"].tiers] == [
        (D(0), D("0.5")),
        (D(100), D("0.4")),
    ]
    assert by_type["reserved_1y"].tiers[0].usd == D("0.1")
    assert by_type["on_demand"].operation == "P"
    assert by_type["on_demand"].attributes == {"sku": "S", "arm": "A"}


def test_sync_refuses_another_currency() -> None:
    with pytest.raises(ValueError, match="USD"):
        extract(
            [item(currencyCode="AUD")],
            "Svc",
            "australiaeast",
            "region",
            ".*",
            "https://prices.azure.com/x",
            datetime(2026, 12, 3, tzinfo=UTC),
        )


def test_single_vms_are_priced_and_missing_prices_are_shown(
    catalog: Catalog, book: PriceBook
) -> None:
    path = TESTS / "azure" / "azure_extras.json"
    found = estimate(ArchitectureIR.model_validate_json(path.read_text("utf-8")), catalog, book)
    vm = {line.id: line for line in found.lines if line.node_id == "box"}
    assert vm["instances"].status == "priced" and vm["instances"].quantity == D("730")
    unpriced = {(x.node_id, x.id) for x in found.lines if x.status != "priced"}
    assert {("cluster", "not_priced"), ("site", "not_priced")} <= unpriced
    assert not found.complete
