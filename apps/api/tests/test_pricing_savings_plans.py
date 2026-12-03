"""Commitment totals for containers and functions use Savings Plan rates (section 10, FR-08)."""

from datetime import UTC, datetime
from decimal import Decimal as D
from pathlib import Path
from typing import Any

from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.pricing import sync_aws, sync_azure
from cloudforge.pricing.engine import estimate
from cloudforge.pricing.models import PriceBook, PriceSku, Tier

TESTS = Path(__file__).parent
NOW = datetime(2026, 1, 2, tzinfo=UTC)


def on_demand(service: str, sku: str, usage: str, price: str) -> PriceSku:
    return PriceSku(
        cloud="aws", service=service, sku_id=sku, region="ap-southeast-2", usage=usage,
        price_type="on_demand", unit="Hrs", tiers=[Tier(start=D(0), usd=D(price))],
        effective_date=NOW.date(), source_url="https://example.com", fetched_at=NOW,
    )  # fmt: skip


def plan(sku: str, years: str, option: str, family: str = "ComputeSavingsPlans") -> dict[str, Any]:
    return {
        "sku": sku,
        "productFamily": family,
        "attributes": {"purchaseOption": option, "purchaseTerm": years},
    }


def term(sku: str, discounted: str, price: str) -> dict[str, Any]:
    return {
        "sku": sku,
        "effectiveDate": "2025-10-15T09:32:13Z",
        "rates": [{"discountedSku": discounted, "discountedRate": {"price": price}}],
    }


def test_aws_rates_attach_to_the_on_demand_sku_they_discount() -> None:
    document = {
        "products": [
            plan("one", "1yr", "No Upfront"),
            plan("three", "3yr", "No Upfront"),
            plan("upfront", "1yr", "All Upfront"),
            plan("ec2", "1yr", "No Upfront", "EC2InstanceSavingsPlans"),
        ],
        "terms": {
            "savingsPlan": [
                term("one", "VCPU", "0.03"),
                term("three", "VCPU", "0.02"),
                term("upfront", "VCPU", "0.01"),
                term("ec2", "VCPU", "0.001"),
                term("one", "SOMETHING-ELSE", "9"),
            ]
        },
    }
    base = on_demand("AmazonECS", "VCPU", "Fargate-vCPU-Hours:perCPU", "0.05")
    found = sync_aws.savings(document, [base], "https://example.com/plans", NOW)
    assert {(s.price_type, s.tiers[0].usd) for s in found} == {
        ("savings_1y", D("0.03")),
        ("savings_3y", D("0.02")),
    }
    assert all(s.sku_id == "VCPU" and s.usage == base.usage for s in found)


def test_azure_rates_come_from_the_meter_itself() -> None:
    item = {
        "type": "Consumption", "currencyCode": "USD", "effectiveStartDate": "2025-01-01T00:00:00Z",
        "tierMinimumUnits": 0, "retailPrice": "0.000034", "meterId": "m1", "skuName": "Standard",
        "meterName": "Standard vCPU Active Usage", "productName": "Azure Container Apps",
        "armSkuName": "", "unitOfMeasure": "1 Second",
        "savingsPlan": [
            {"retailPrice": "0.0000289", "term": "1 Year"},
            {"retailPrice": "0.00002822", "term": "3 Years"},
        ],
    }  # fmt: skip
    args = ("Azure Container Apps", "australiaeast", "region", ".*", "https://example.com", NOW)
    with_plan = sync_azure.extract([item], *args, savings_plan=True)
    assert {s.price_type: s.tiers[0].usd for s in with_plan} == {
        "on_demand": D("0.000034"),
        "savings_1y": D("0.0000289"),
        "savings_3y": D("0.00002822"),
    }
    assert [s.price_type for s in sync_azure.extract([item], *args)] == ["on_demand"]


def test_the_engine_uses_savings_rates_for_container_commitments(catalog: Catalog) -> None:
    book = PriceBook.model_validate_json(
        (TESTS / "fixtures" / "prices_ap-southeast-2.json").read_text("utf-8")
    )
    ir = ArchitectureIR.model_validate_json(
        (TESTS / "golden" / "container_platform.json").read_text("utf-8")
    )
    vcpu = next(s for s in book.skus if s.usage == "Fargate-vCPU-Hours:perCPU")
    half = [Tier(start=D(0), usd=vcpu.tiers[0].usd / 2)]
    extra = [vcpu.model_copy(update={"price_type": t, "tiers": half})
             for t in ("savings_1y", "savings_3y")]  # fmt: skip
    found = estimate(ir, catalog, book.model_copy(update={"skus": [*book.skus, *extra]}))
    lines = [x for x in found.lines if x.id == "vcpu" and x.on_demand]
    assert lines
    for line in lines:
        assert line.reserved_1y is not None and line.on_demand is not None
        assert abs(line.reserved_1y - line.on_demand / 2) <= D("0.01")
        assert line.commitment and "on demand used" not in line.label
