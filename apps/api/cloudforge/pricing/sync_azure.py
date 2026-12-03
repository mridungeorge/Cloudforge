"""Fetch Azure prices from the public Retail Prices API and keep the meters the recipes use.

The API needs no credentials. Prices are public list prices in USD.
"""

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from cloudforge.pricing.models import PriceBook, PriceSku, PriceType, Tier

BASE = "https://prices.azure.com/api/retail/prices"
TERMS: dict[str, PriceType] = {"1 Year": "reserved_1y", "3 Years": "reserved_3y"}
PLAN_TERMS: dict[str, PriceType] = {"1 Year": "savings_1y", "3 Years": "savings_3y"}
# Savings plan rates are only returned by this version of the API.
PLAN_API = "2023-01-01-preview"
HOURS_PER_YEAR = Decimal(8760)
MAX_PAGES = 100


def query_url(service: str, location: str, savings_plan: bool = False) -> str:
    query = {"$filter": f"serviceName eq '{service}' and armRegionName eq '{location}'"}
    if savings_plan:
        query = {"api-version": PLAN_API} | query
    return BASE + "?" + urllib.parse.urlencode(query)


def fetch(url: str) -> list[dict[str, Any]]:
    """Follow every page. The API throttles, so 429 is retried after a pause."""
    items: list[dict[str, Any]] = []
    pages = 0
    while url:
        if not url.startswith("https://prices.azure.com"):
            raise ValueError(f"unexpected page address: {url}")
        request = urllib.request.Request(url, headers={"User-Agent": "cloudforge-price-sync"})
        for attempt in range(6):
            try:
                with urllib.request.urlopen(request, timeout=120) as response:
                    data = json.load(response, parse_float=Decimal)
                break
            except urllib.error.HTTPError as error:
                if error.code != 429 or attempt == 5:
                    raise
                time.sleep(15 * (attempt + 1))
        items.extend(data["Items"])
        url = data.get("NextPageLink") or ""
        pages += 1
        if pages >= MAX_PAGES and url:
            raise ValueError("more price pages than expected; narrow the rule")
    return items


def _key(item: dict[str, Any]) -> str:
    fields = ("productName", "skuName", "meterName", "armSkuName", "unitOfMeasure")
    return " | ".join(str(item[k]) for k in fields)


def extract(
    items: Iterable[dict[str, Any]],
    service: str,
    region: str,
    source: str,
    keep: str,
    url: str,
    fetched_at: datetime,
    savings_plan: bool = False,
) -> list[PriceSku]:
    """One PriceSku per meter and price type, with the meter's tiers in order."""
    pattern = re.compile(keep)
    today = fetched_at.date().isoformat()
    latest: dict[tuple[str, str, PriceType, Decimal], dict[str, Any]] = {}
    for item in items:
        if not pattern.fullmatch(_key(item)):
            continue
        if item["type"] == "Consumption":
            price_type: PriceType = "on_demand"
        elif item["type"] == "Reservation" and item.get("reservationTerm") in TERMS:
            price_type = TERMS[item["reservationTerm"]]
        else:
            continue
        if item["currencyCode"] != "USD":
            raise ValueError(f"expected USD, got {item['currencyCode']}")
        if item["effectiveStartDate"][:10] > today:
            continue
        start = Decimal(str(item["tierMinimumUnits"]))
        slot = (item["meterId"], item["skuName"], price_type, start)
        current = latest.get(slot)
        if current is None or item["effectiveStartDate"] > current["effectiveStartDate"]:
            latest[slot] = item
            if savings_plan and price_type == "on_demand":
                for plan in item.get("savingsPlan") or []:
                    if kind := PLAN_TERMS.get(plan["term"]):
                        committed = (item["meterId"], item["skuName"], kind, start)
                        latest[committed] = item | {"retailPrice": plan["retailPrice"]}

    grouped: dict[tuple[str, str, PriceType], list[tuple[Decimal, dict[str, Any]]]] = {}
    for (meter, sku_name, price_type, start), item in latest.items():
        grouped.setdefault((meter, sku_name, price_type), []).append((start, item))

    skus = []
    for (meter, sku_name, price_type), group in grouped.items():
        group.sort(key=lambda pair: pair[0])
        first = group[0][1]
        tiers = []
        for start, item in group:
            price = Decimal(str(item["retailPrice"]))
            if price_type in TERMS.values():
                # A reservation's retail price is the total for the whole term.
                years = Decimal(1 if price_type == "reserved_1y" else 3)
                price = (price / (years * HOURS_PER_YEAR)).quantize(Decimal("0.0000000001"))
                price = price.normalize()
            tiers.append(Tier(start=start, usd=price))
        skus.append(
            PriceSku(
                cloud="azure",
                service=service,
                sku_id=f"{meter}/{sku_name}",
                region=region,
                source="global" if source == "global" else "region",
                usage=first["meterName"],
                operation=first["productName"],
                attributes={"sku": sku_name, "arm": first["armSkuName"]},
                price_type=price_type,
                unit=first["unitOfMeasure"],
                tiers=tiers,
                effective_date=date.fromisoformat(first["effectiveStartDate"][:10]),
                source_url=url,
                fetched_at=fetched_at,
            )
        )
    return skus


def load_rules(catalog_root: Path) -> list[dict[str, Any]]:
    """Sync rules, with ``{compute}`` replaced by the catalog's VM sizes."""
    recipes = yaml.safe_load((catalog_root / "recipes" / "azure.yaml").read_text("utf-8"))
    sizes = yaml.safe_load((catalog_root / "sizes" / "azure.yaml").read_text("utf-8"))
    machines = "|".join(
        rf"{re.escape(e['product'])} \| [^|]* \| {re.escape(e['meter'])} \| [^|]*"
        for e in sizes["compute"]
    )
    rules: list[dict[str, Any]] = recipes["sources"]
    for rule in rules:
        rule["keep"] = rule["keep"].replace("{compute}", f"(?:{machines})")
    return rules


def sync(
    catalog_root: Path, region: str, from_dir: Path | None = None, now: datetime | None = None
) -> PriceBook:
    """``from_dir`` reads saved API items from <serviceName with _>__<location>.json."""
    fetched_at = now or datetime.now(UTC).replace(microsecond=0)
    publications: dict[str, str] = {}
    skus: list[PriceSku] = []
    for rule in load_rules(catalog_root):
        service = rule["service"]
        location = region if rule["location"] == "region" else rule["location"]
        plan = bool(rule.get("savings_plan"))
        url = query_url(service, location, plan)
        if from_dir is None:
            items = fetch(url)
        else:
            name = f"{service.replace(' ', '_')}__{location.replace(' ', '_')}.json"
            items = json.loads((from_dir / name).read_text("utf-8"), parse_float=Decimal)
        source = "region" if rule["location"] == "region" else "global"
        found = extract(items, service, region, source, rule["keep"], url, fetched_at, plan)
        skus.extend(found)
        newest = max((s.effective_date.isoformat() for s in found), default="")
        publications[service] = max(newest, publications.get(service, ""))
    skus.sort(key=lambda s: (s.service, s.operation, s.usage, s.price_type, s.sku_id))
    return PriceBook(
        cloud="azure", region=region, fetched_at=fetched_at, publications=publications, skus=skus
    )
