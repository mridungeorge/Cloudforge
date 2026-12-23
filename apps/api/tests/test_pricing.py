"""Pricing engine (brief section 10). Covers FR-07 and FR-08.

The golden totals below were worked out line by line from AWS's published unit prices for
ap-southeast-2 (the frozen copy in fixtures/). They are not read back from the engine.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.pricing.engine import Estimate, estimate, tiered
from cloudforge.pricing.formula import FormulaError, evaluate
from cloudforge.pricing.models import PriceBook, PriceSku, Tier
from cloudforge.pricing.sync_aws import extract, normalise_usage

TESTS = Path(__file__).parent
D = Decimal


@pytest.fixture(scope="module")
def book() -> PriceBook:
    path = TESTS / "fixtures" / "prices_ap-southeast-2.json"
    return PriceBook.model_validate_json(path.read_text("utf-8"))


def design(name: str) -> ArchitectureIR:
    return ArchitectureIR.model_validate_json(
        (TESTS / "golden" / f"{name}.json").read_text("utf-8")
    )


def run(name: str, catalog: Catalog, book: PriceBook) -> Estimate:
    return estimate(design(name), catalog, book)


PLATFORM = D("1.00") + 5 * D("0.025")  # platform key, 5 GB of flow and audit logs
MONITORING = 10 * D("0.67") + D(10) * 365 / 30 * D("0.033") + 10 * D("0.10")
NAT_3 = 2190 * D("0.059") + 100 * D("0.059") + 2190 * D("0.005")
ALB_3 = 730 * D("0.0252") + 292 * D("0.008") + 2190 * D("0.005")
DB_MULTI_AZ = 730 * D("0.468") + 100 * D("0.276")
WAF = D(5) + 3 * D(1) + D("0.60")

HAND = {
    "three_tier": sum(
        [
            PLATFORM,
            NAT_3,
            D("0.50") + D("0.40"),  # zone and 1M queries
            100 * D("0.114") + D("1.25"),  # CloudFront transfer and HTTPS requests
            WAF,
            ALB_3,
            1460 * D("0.0528") + 60 * D("0.096"),  # two t3.medium and their disks
            DB_MULTI_AZ,
            1460 * D("0.0384"),  # two cache.t4g.small
            100 * D("0.025") + D("2.75") + D("0.22"),  # assets
            200 * D("0.095"),  # RDS backup storage
            MONITORING,
        ]
    ),
    "serverless_api": sum(
        [
            PLATFORM,
            MONITORING,  # created even though no node is drawn
            D("1.29"),  # 1M HTTP API requests
            2 * (50000 * D("0.0000166667") + D("0.20")),  # two functions
            10 * D("0.000000") + D("1.425") + D("1.42") + D("2.28"),  # table; 25 GB free
            D("0.40"),  # queue
            D("0.40") + D("0.05"),  # one secret
            200 * D("0.114"),  # DynamoDB backups
            20 * D("0.114"),  # internet transfer
        ]
    ),
    "container_platform": sum(
        [
            PLATFORM,
            NAT_3,
            WAF,
            ALB_3,
            1460 * D("0.04856") + 2920 * D("0.00532"),  # two 1 vCPU / 2 GB tasks
            DB_MULTI_AZ,
            D(0),  # SNS: first million requests are free
            D("0.40"),  # queue
            D("1.00") + D("0.03"),  # customer key
            MONITORING,
            50 * D("0.114"),
        ]
    ),
}


@pytest.mark.parametrize("name", sorted(HAND))
def test_golden_totals_match_hand_calculation(name: str, catalog: Catalog, book: PriceBook) -> None:
    result = run(name, catalog, book)
    assert result.complete, result.unavailable
    assert abs(result.totals.on_demand - HAND[name]) / HAND[name] < D("0.01")


def test_every_priced_line_names_its_source(catalog: Catalog, book: PriceBook) -> None:
    for line in run("three_tier", catalog, book).lines:
        assert line.sku_id and line.source_url and line.fetched_at, line.id


def test_commitments_are_separate_and_lower(catalog: Catalog, book: PriceBook) -> None:
    totals = run("three_tier", catalog, book).totals
    assert totals.reserved_3y < totals.reserved_1y < totals.on_demand


def test_range_brackets_the_estimate(catalog: Catalog, book: PriceBook) -> None:
    result = run("serverless_api", catalog, book)
    assert result.low and result.high
    assert result.low.on_demand < result.totals.on_demand < result.high.on_demand


def test_transfer_lines_are_always_shown(catalog: Catalog, book: PriceBook) -> None:
    ids = {
        line.id for line in run("three_tier", catalog, book).lines if line.node_id == "_transfer"
    }
    assert ids == {"internet", "cross_zone"}


def test_missing_price_is_loud(catalog: Catalog, book: PriceBook) -> None:
    without = book.model_copy(update={"skus": [s for s in book.skus if s.service != "AmazonRDS"]})
    result = run("three_tier", catalog, without)
    assert not result.complete
    line = next(x for x in result.lines if x.node_id == "db" and x.id == "instances")
    assert line.status == "price_unavailable"
    assert line.on_demand is None
    assert any("db" in text for text in result.unavailable)


def test_unknown_override_size_is_unavailable_not_guessed(
    catalog: Catalog, book: PriceBook
) -> None:
    ir = design("three_tier")
    web = next(n for n in ir.nodes if n.id == "web")
    web.overrides.aws["instance_type"] = "x2gd.16xlarge"
    result = estimate(ir, catalog, book)
    assert not result.complete


def test_graduated_tiers() -> None:
    sku = PriceSku(
        cloud="aws",
        service="s",
        sku_id="x",
        region="r",
        usage="u",
        price_type="on_demand",
        unit="GB",
        tiers=[Tier(start=D(0), usd=D(0)), Tier(start=D(25), usd=D("0.5"))],
        effective_date=date(2026, 1, 1),
        source_url="https://example.com",
        fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert tiered(D(10), sku) == 0
    assert tiered(D(35), sku) == D("5.0")


@pytest.mark.parametrize(
    "text", ["__import__('os')", "a.__class__", "[1][0]", "open('x')", "2 ** 10", "missing + 1"]
)
def test_formulas_cannot_run_code(text: str) -> None:
    with pytest.raises(FormulaError):
        evaluate(text, {"a": 1})


def test_formula_uses_decimal() -> None:
    assert evaluate("max(a * 0.1, 0.2) + ceil(1.2)", {"a": 3}) == D("2.3")


def test_normalise_usage() -> None:
    assert normalise_usage("APS2-BoxUsage:t3.medium") == "BoxUsage:t3.medium"
    assert normalise_usage("ap-southeast-2-KMS-Keys") == "KMS-Keys"
    assert normalise_usage("Request") == "Request"


def test_extract_amortises_upfront_reservations() -> None:
    base = {
        "SKU": "A",
        "usageType": "APS2-InstanceUsage:db.x",
        "operation": "op",
        "EffectiveDate": "2026-01-01",
        "StartingRange": "0",
    }
    reserved = base | {
        "OfferTermCode": "T",
        "TermType": "Reserved",
        "OfferingClass": "standard",
        "LeaseContractLength": "3yr",
        "PurchaseOption": "Partial Upfront",
    }
    on_demand = {"OfferTermCode": "O", "TermType": "OnDemand", "Unit": "Hrs", "PricePerUnit": "0.5"}
    rows = [
        reserved | {"Unit": "Hrs", "PricePerUnit": "0.10"},
        reserved | {"Unit": "Quantity", "PricePerUnit": "2628"},
        base | on_demand,
    ]
    skus = extract(
        iter(rows),
        "AmazonRDS",
        "ap-southeast-2",
        "region",
        {"keep": "InstanceUsage:.*"},
        "https://example.com",
        datetime(2026, 1, 1, tzinfo=UTC),
    )
    prices = {s.price_type: s.tiers[0].usd for s in skus}
    assert prices == {"on_demand": D("0.5"), "reserved_3y": D("0.2000000000")}


def test_a_part_run_part_time_is_not_shown_cheaper_reserved(
    catalog: Catalog, book: PriceBook
) -> None:
    """A reservation bills all 730 hours. Run 200 hours a month, the Multi-AZ database costs
    more reserved than on demand, so the commitment columns keep the on-demand figure instead of
    showing a saving that does not exist."""
    ir = design("three_tier")
    for node in ir.nodes:
        if node.kind == "sql_database":
            node.usage = {**(node.usage or {}), "hours_per_month": 200}
    found = estimate(ir, catalog, book)
    (db,) = [line for line in found.lines if line.kind == "sql_database" and line.id == "instances"]
    assert db.on_demand == D(200) * D("0.468")
    assert db.reserved_1y == db.on_demand and db.reserved_3y == db.on_demand
    for line in found.lines:
        if line.on_demand is not None:
            assert line.reserved_1y is not None and line.reserved_1y <= line.on_demand
            assert line.reserved_3y is not None and line.reserved_3y <= line.on_demand


def test_static_site_traffic_is_charged_once(catalog: Catalog, book: PriceBook) -> None:
    """The static site's recipe prices delivery through the CloudFront distribution the
    generator adds; the same GB must not be charged again as internet egress."""
    ir = ArchitectureIR.model_validate(
        {
            "schema_version": "1.0",
            "project": {"name": "site", "environment": "prod", "owner": "team"},
            "requirements": {"workload_type": "web"},
            "placement": {"primary_region": "au_east", "zones": 2},
            "nodes": [
                {
                    "id": "site",
                    "kind": "static_site",
                    "name": "Site",
                    "usage": {"data_gb_month": 10},
                }
            ],
            "edges": [
                {
                    "from": "internet",
                    "to": "site",
                    "protocol": "https",
                    "port": 443,
                    "exposure": "public",
                    "data_gb_month": 10,
                }
            ],
        }
    )
    found = estimate(ir, catalog, book)
    egress = [line for line in found.lines if line.node_id == "_transfer" and line.id == "internet"]
    assert all(line.quantity == 0 for line in egress)
    (delivery,) = [line for line in found.lines if line.node_id == "site" and line.id == "transfer"]
    assert delivery.quantity == 10
