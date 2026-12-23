"""Google Cloud prices from the Cloud Billing Catalog API (brief section 10).

The API needs a key, read from CLOUD_BILLING_API_KEY. The key is sent in a header and never
appears in a URL, a stored price or an error message.
"""

import http.client
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

import yaml

from cloudforge.pricing.models import PriceBook, PriceSku, PriceType, Tier

API = "https://cloudbilling.googleapis.com/v1/services"
# The public page for one SKU; the API address itself needs a key.
PAGE = "https://cloud.google.com/skus?filter="
KEY_NAME = "CLOUD_BILLING_API_KEY"
# How the API writes units, and how an estimate shows them.
UNITS = {
    "h": "hour",
    "s": "second",
    "mo": "month",
    "count": "each",
    "GiBy": "GiB",
    "TiBy": "TiB",
    "GiBy.mo": "GiB-month",
    "GiBy.h": "GiB-hour",
    "GiBy.s": "GiB-second",
}
USAGE_TYPES = {"on_demand": "OnDemand", "reserved_1y": "Commit1Yr", "reserved_3y": "Commit3Yr"}


ATTEMPTS = 4


class PriceKeyError(Exception):
    pass


def has_key() -> bool:
    return bool(os.environ.get(KEY_NAME))


def _page(url: str, key: str) -> dict[str, Any]:
    """One page, tried again when the connection stalls or the service is busy."""
    request = urllib.request.Request(
        url, headers={"User-Agent": "cloudforge-price-sync", "X-Goog-Api-Key": key}
    )
    reason = ""
    for attempt in range(ATTEMPTS):
        if attempt:
            time.sleep(5 * attempt)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return cast(dict[str, Any], json.loads(response.read()))
        except urllib.error.HTTPError as error:
            # The reply can quote the request, so only the status is passed on.
            reason = f"answered {error.code}"
            if error.code not in (429, 500, 502, 503, 504):
                break
        except (TimeoutError, urllib.error.URLError, http.client.HTTPException):
            reason = "did not answer in time"
    raise PriceKeyError(f"the Cloud Billing API {reason}")


@lru_cache
def fetch(service_id: str) -> list[dict[str, Any]]:
    """Every SKU of one service. Kept for the run, because each list covers all regions."""
    key = os.environ.get(KEY_NAME)
    if not key:
        raise PriceKeyError(f"set {KEY_NAME} to read Google Cloud prices")
    skus: list[dict[str, Any]] = []
    token = ""
    while True:
        page = _page(f"{API}/{service_id}/skus?pageSize=2000&pageToken={token}", key)
        skus.extend(page.get("skus", []))
        token = page.get("nextPageToken", "")
        if not token:
            return skus


def _tiers(expression: Mapping[str, Any]) -> list[Tier]:
    for rate in expression.get("tieredRates", []):
        if rate["unitPrice"]["currencyCode"] != "USD":
            raise ValueError("Google Cloud prices must be in USD")
    return [
        Tier(
            start=Decimal(str(rate["startUsageAmount"])),
            usd=Decimal(rate["unitPrice"].get("units") or 0)
            + Decimal(rate["unitPrice"].get("nanos") or 0) / 10**9,
        )
        for rate in expression.get("tieredRates", [])
    ]


def extract(
    items: list[dict[str, Any]],
    service: str,
    region: str,
    prices: Mapping[str, str | Mapping[str, str]],
    place: str,
    fetched_at: datetime,
    any_region: bool = False,
) -> list[PriceSku]:
    """The named prices. A name keeps every SKU that matches it exactly, so a second match is
    seen by ``PriceBook.find`` and reported as unavailable instead of guessed. ``any_region``
    is for a worldwide price that Google lists under its first regions only."""
    found = []
    for usage, wanted in prices.items():
        described = {"on_demand": wanted} if isinstance(wanted, str) else wanted
        for price_type, text in described.items():
            vpn_region = region.replace("-", "").capitalize()
            description = text.format(place=place, region=region, vpn_region=vpn_region)
            for item in items:
                if (
                    item["description"] != description
                    or item["category"]["usageType"] != USAGE_TYPES[price_type]
                    or not (any_region or {region, "global"} & set(item["serviceRegions"]))
                ):
                    continue
                latest = item["pricingInfo"][0]
                expression = latest["pricingExpression"]
                tiers = _tiers(expression)
                if not tiers:
                    continue
                found.append(
                    PriceSku(
                        cloud="gcp",
                        service=service,
                        sku_id=item["skuId"],
                        region=region,
                        usage=usage,
                        operation=description,
                        price_type=cast(PriceType, price_type),
                        unit=UNITS.get(expression["usageUnit"], expression["usageUnit"]),
                        tiers=tiers,
                        effective_date=date.fromisoformat(latest["effectiveTime"][:10]),
                        source_url=PAGE + item["skuId"],
                        fetched_at=fetched_at,
                    )
                )
    return found


def sync(
    catalog_root: Path, region: str, from_dir: Path | None = None, now: datetime | None = None
) -> PriceBook:
    """``from_dir`` reads saved API items from <service id>.json."""
    fetched_at = now or datetime.now(UTC).replace(microsecond=0)
    recipes = yaml.safe_load((catalog_root / "recipes" / "gcp.yaml").read_text("utf-8"))
    place = recipes["places"][region]
    skus: list[PriceSku] = []
    publications: dict[str, str] = {}
    for service, rule in recipes["sources"].items():
        if from_dir is None:
            items = fetch(rule["id"])
        else:
            items = json.loads((from_dir / f"{rule['id']}.json").read_text("utf-8"))["skus"]
        found = extract(items, service, region, rule["prices"], place, fetched_at)
        found += extract(items, service, region, rule.get("worldwide", {}), place, fetched_at, True)
        skus.extend(found)
        publications[service] = max((s.effective_date.isoformat() for s in found), default="")
    skus.sort(key=lambda s: (s.service, s.usage, s.price_type, s.sku_id))
    return PriceBook(
        cloud="gcp", region=region, fetched_at=fetched_at, publications=publications, skus=skus
    )


def missing(catalog_root: Path, book: PriceBook) -> list[str]:
    """Prices a recipe names that the book does not hold exactly once."""
    recipes = yaml.safe_load((catalog_root / "recipes" / "gcp.yaml").read_text("utf-8"))
    problems = []
    for service, rule in recipes["sources"].items():
        for usage, wanted in {**rule["prices"], **rule.get("worldwide", {})}.items():
            held = book.find(service, usage)
            for price_type in ["on_demand"] if isinstance(wanted, str) else wanted:
                if price_type not in held:
                    problems.append(f"{service}: {usage} ({price_type})")
    return problems
