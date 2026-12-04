"""Fetch AWS prices from the public bulk offer files and keep the SKUs the recipes use.

The files need no credentials. AWS says they are informational and the pricing page prevails.
"""

import csv
import json
import re
import shutil
import tempfile
import urllib.request
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from cloudforge.catalog.sizes import rds_usage_size
from cloudforge.pricing.models import PriceBook, PriceSku, PriceType, Tier

BASE = "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws"
ATTRIBUTES = ("Database Engine", "Deployment Option")
TERMS: dict[str, PriceType] = {"1yr": "reserved_1y", "3yr": "reserved_3y"}
HOURS_PER_YEAR = Decimal(8760)
PLANS = "https://pricing.us-east-1.amazonaws.com/savingsPlan/v1.0/aws/AWSComputeSavingsPlan"
PLAN_TERMS: dict[str, PriceType] = {"1yr": "savings_1y", "3yr": "savings_3y"}


def source_url(service: str, region: str, source: str) -> str:
    middle = "current" if source == "global" else f"current/{region}"
    return f"{BASE}/{service}/{middle}/index.csv"


def normalise_usage(usage: str) -> str:
    """Drop the region prefix so one recipe works in every region."""
    return re.sub(r"^(APS\d+|[a-z]{2}-[a-z]+-\d)-", "", usage)


def download(url: str, target: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "cloudforge-price-sync"})
    with urllib.request.urlopen(request, timeout=600) as response, target.open("wb") as out:
        shutil.copyfileobj(response, out)


def read_offer(path: Path) -> tuple[str, Iterator[dict[str, str]]]:
    """Return the publication date and a streaming iterator over the rows."""
    handle = path.open(newline="", encoding="utf-8")
    reader = csv.reader(handle)
    meta = {row[0]: row[1] for row in (next(reader) for _ in range(5))}
    header = next(reader)

    def rows() -> Iterator[dict[str, str]]:
        with handle:
            for line in reader:
                yield dict(zip(header, line, strict=False))

    return meta["Publication Date"], rows()


def extract(
    rows: Iterator[dict[str, str]],
    service: str,
    region: str,
    source: str,
    rule: dict[str, Any],
    url: str,
    fetched_at: datetime,
) -> list[PriceSku]:
    keep = re.compile(rule["keep"])
    wanted = {k: re.compile(v) for k, v in rule.get("attributes", {}).items()}
    operations = re.compile(rule["operations"]) if "operations" in rule else None
    prefix = rule.get("global_prefix", "")
    grouped: dict[tuple[str, str], list[dict[str, str]]] = {}

    for row in rows:
        usage = row.get("usageType", "")
        if source == "global":
            # Global files mix every location; only the configured prefix belongs here.
            if not usage.startswith(prefix) or (not prefix and normalise_usage(usage) != usage):
                continue
            usage = usage.removeprefix(prefix)
        else:
            if usage.startswith("Global-"):
                continue  # account-wide free allowances
            usage = normalise_usage(usage)
        if not keep.fullmatch(usage):
            continue
        if operations and not operations.fullmatch(row.get("operation", "")):
            continue
        if any(not p.fullmatch(row.get(k, "")) for k, p in wanted.items()):
            continue
        if row["TermType"] == "Reserved":
            if row.get("OfferingClass") not in ("standard", ""):
                continue
            if row.get("PurchaseOption") not in ("No Upfront", "Partial Upfront"):
                continue
        elif row["TermType"] != "OnDemand":
            continue
        row["usageType"] = usage
        grouped.setdefault((row["SKU"], row["OfferTermCode"]), []).append(row)

    skus: dict[tuple[str, str], PriceSku] = {}
    for (sku_id, _), group in sorted(grouped.items()):
        first = group[0]
        reserved = first["TermType"] == "Reserved"
        option = first.get("PurchaseOption", "")
        price_type: PriceType = "on_demand"
        attributes = {k: first[k] for k in ATTRIBUTES if first.get(k)}
        if reserved:
            term = TERMS.get(first.get("LeaseContractLength", ""))
            if term is None:
                continue
            price_type = term
            years = Decimal(1 if term == "reserved_1y" else 3)
            hourly = sum(
                (Decimal(r["PricePerUnit"]) for r in group if r["Unit"] != "Quantity"), Decimal(0)
            )
            upfront = sum(
                (Decimal(r["PricePerUnit"]) for r in group if r["Unit"] == "Quantity"), Decimal(0)
            )
            rate = hourly + (upfront / (years * HOURS_PER_YEAR))
            tiers = [Tier(start=Decimal(0), usd=rate.quantize(Decimal("0.0000000001")))]
            unit = "Hrs"
            attributes["purchase_option"] = option
        else:
            ordered = sorted(group, key=lambda r: Decimal(r.get("StartingRange") or "0"))
            tiers = [
                Tier(start=Decimal(r.get("StartingRange") or "0"), usd=Decimal(r["PricePerUnit"]))
                for r in ordered
            ]
            unit = first["Unit"]
        sku = PriceSku(
            cloud="aws",
            service=service,
            sku_id=sku_id,
            region=region,
            source="global" if source == "global" else "region",
            usage=first["usageType"],
            operation=first.get("operation", ""),
            attributes=attributes,
            price_type=price_type,
            unit=unit,
            tiers=tiers,
            effective_date=date.fromisoformat(first["EffectiveDate"][:10]),
            source_url=url,
            fetched_at=fetched_at,
        )
        # Prefer No Upfront when a reservation is sold both ways.
        current = skus.get((sku_id, price_type))
        if current is None or option == "No Upfront":
            skus[(sku_id, price_type)] = sku
    return list(skus.values())


def savings(
    document: dict[str, Any], base: list[PriceSku], url: str, fetched_at: datetime
) -> list[PriceSku]:
    """Compute Savings Plan rates, No Upfront, for the on-demand SKUs already in the book."""
    discounted = {s.sku_id: s for s in base if s.price_type == "on_demand"}
    plans = {
        p["sku"]: PLAN_TERMS[p["attributes"]["purchaseTerm"]]
        for p in document["products"]
        if p["productFamily"] == "ComputeSavingsPlans"
        and p["attributes"]["purchaseOption"] == "No Upfront"
        and p["attributes"]["purchaseTerm"] in PLAN_TERMS
    }
    found: dict[tuple[str, PriceType], PriceSku] = {}
    for term in document["terms"]["savingsPlan"]:
        price_type = plans.get(term["sku"])
        if price_type is None:
            continue
        for rate in term["rates"]:
            sku = discounted.get(rate["discountedSku"])
            if sku is None:
                continue
            tier = Tier(start=Decimal(0), usd=Decimal(rate["discountedRate"]["price"]))
            found[(sku.sku_id, price_type)] = sku.model_copy(
                update={
                    "price_type": price_type,
                    "tiers": [tier],
                    "effective_date": date.fromisoformat(term["effectiveDate"][:10]),
                    "source_url": url,
                    "fetched_at": fetched_at,
                }
            )
    return list(found.values())


def savings_url(region: str) -> str:
    """The current file for one region, from the plan's region index."""
    request = urllib.request.Request(
        f"{PLANS}/current/region_index.json", headers={"User-Agent": "cloudforge-price-sync"}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        index = json.load(response)
    path = next(r["versionUrl"] for r in index["regions"] if r["regionCode"] == region)
    if not str(path).startswith("/savingsPlan/"):
        raise ValueError(f"unexpected savings plan address: {path}")
    return f"https://pricing.us-east-1.amazonaws.com{path}"


def load_savings_services(catalog_root: Path) -> list[str]:
    recipes = yaml.safe_load((catalog_root / "recipes" / "aws.yaml").read_text("utf-8"))
    return list(recipes.get("savings_plans", []))


def load_rules(catalog_root: Path) -> dict[str, dict[str, Any]]:
    """Per-service sync rules, with ``{ladder}`` replaced by the catalog's instance sizes."""
    recipes = yaml.safe_load((catalog_root / "recipes" / "aws.yaml").read_text("utf-8"))
    sizes = yaml.safe_load((catalog_root / "sizes" / "aws.yaml").read_text("utf-8"))
    rules: dict[str, dict[str, Any]] = recipes["sources"]
    for rule in rules.values():
        for ladder, entries in sizes.items():
            names = [str(e["type"]) for e in entries]
            if ladder == "database":  # the RDS file abbreviates the larger classes
                names = [rds_usage_size(n) for n in names]
            options = "|".join(re.escape(n) for n in names)
            rule["keep"] = rule["keep"].replace("{" + ladder + "}", f"({options})")
    return rules


def sync(
    catalog_root: Path, region: str, from_dir: Path | None = None, now: datetime | None = None
) -> PriceBook:
    """``from_dir`` reads already-downloaded files named <service>.csv / <service>Global.csv."""
    fetched_at = now or datetime.now(UTC).replace(microsecond=0)
    publications: dict[str, str] = {}
    skus: list[PriceSku] = []
    with tempfile.TemporaryDirectory(prefix="cloudforge-prices-") as scratch:
        for service, rule in load_rules(catalog_root).items():
            source = "global" if "global_prefix" in rule else "region"
            # Two rules may read the same offer, for example WAF's regional and global prices.
            offer = rule.get("offer", service)
            url = source_url(offer, region, source)
            if from_dir is None:
                path = Path(scratch) / f"{service}.csv"
                download(url, path)
            else:
                path = from_dir / f"{offer}{'Global' if source == 'global' else ''}.csv"
            published, rows = read_offer(path)
            publications[service] = published
            skus.extend(extract(rows, service, region, source, rule, url, fetched_at))
            if from_dir is None:
                path.unlink()
        wanted = set(load_savings_services(catalog_root))
        if wanted:
            # The file is large (hundreds of MB) and covers every service.
            if from_dir is None:
                url = savings_url(region)
                path = Path(scratch) / "ComputeSavingsPlan.json"
                download(url, path)
            else:
                url = f"{PLANS}/current/{region}/index.json"
                path = from_dir / "ComputeSavingsPlan.json"
            if from_dir is None or path.is_file():
                with path.open("rb") as handle:
                    document = json.load(handle)
                publications["ComputeSavingsPlan"] = document["publicationDate"]
                base = [s for s in skus if s.service in wanted]
                skus.extend(savings(document, base, url, fetched_at))
    skus.sort(key=lambda s: (s.service, s.usage, s.operation, s.price_type, s.sku_id))
    return PriceBook(
        cloud="aws", region=region, fetched_at=fetched_at, publications=publications, skus=skus
    )


def write_book(book: PriceBook, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ",\n".join(s.model_dump_json() for s in book.skus)
    head = book.model_dump_json(exclude={"skus"})[:-1]
    path.write_text(f'{head},"skus":[\n{lines}\n]}}\n', encoding="utf-8", newline="\n")
