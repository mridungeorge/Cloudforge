"""Daily check: newer price files, and recipes that no longer match a stored SKU."""

import re
import urllib.request

from cloudforge.catalog.loader import Catalog
from cloudforge.pricing import sync_azure, sync_gcp
from cloudforge.pricing.models import load_book
from cloudforge.pricing.sync_aws import (
    load_rules,
    load_savings_services,
    savings_url,
    source_url,
)


def publication_date(url: str) -> str:
    """Read only the head of a price file."""
    request = urllib.request.Request(
        url, headers={"User-Agent": "cloudforge-price-sync", "Range": "bytes=0-2000"}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        head = response.read(2000).decode("utf-8", "replace")
    for line in head.splitlines():
        if line.startswith('"Publication Date"'):
            return str(line.split(",", 1)[1].strip('"'))
    raise ValueError(f"no publication date in {url}")


def check_azure(catalog: Catalog, regions: list[str]) -> list[str]:
    """The API has no publication date, so compare the stored meters with a fresh fetch."""
    problems = []
    for name in regions:
        region = catalog.regions[name].azure
        book = load_book(catalog.root, "azure", region)
        if book is None:
            problems.append(f"{region}: no Azure price file")
            continue
        fresh = sync_azure.sync(catalog.root, region)
        stored = {(s.sku_id, s.price_type): s.tiers for s in book.skus}
        latest = {(s.sku_id, s.price_type): s.tiers for s in fresh.skus}
        changed = {
            key for key in stored.keys() | latest.keys() if stored.get(key) != latest.get(key)
        }
        if changed:
            problems.append(f"{region}: {len(changed)} Azure prices differ from the stored file")
    return problems


def check_gcp(catalog: Catalog, regions: list[str]) -> list[str]:
    problems = []
    for name in regions:
        region = catalog.regions[name].gcp
        book = load_book(catalog.root, "gcp", region)
        if book is None:
            problems.append(f"{region}: no Google Cloud price file")
            continue
        fresh = sync_gcp.sync(catalog.root, region)
        stored = {(s.sku_id, s.price_type): s.tiers for s in book.skus}
        latest = {(s.sku_id, s.price_type): s.tiers for s in fresh.skus}
        if changed := {k for k in stored | latest if stored.get(k) != latest.get(k)}:
            problems.append(f"{region}: {len(changed)} Google Cloud prices differ from the file")
        problems += [f"{region}: {gone}" for gone in sync_gcp.missing(catalog.root, fresh)]
    return problems


def check(catalog: Catalog, regions: list[str]) -> list[str]:
    problems = []
    rules = load_rules(catalog.root)
    for name in regions:
        region = catalog.regions[name].aws
        book = load_book(catalog.root, "aws", region)
        if book is None:
            problems.append(f"{region}: no price file")
            continue
        stored = {(s.service, s.usage) for s in book.skus}
        for service, rule in rules.items():
            if not any(s == service for s, _ in stored):
                problems.append(f"{region}: {service} matches no SKU")
            source = "global" if "global_prefix" in rule else "region"
            url = source_url(rule.get("offer", service), region, source)
            latest = publication_date(url)
            if latest > book.publications.get(service, ""):
                problems.append(f"{region}: {service} has a newer price file ({latest})")
        # The plan file's address carries its publication time.
        if load_savings_services(catalog.root):
            stamp = savings_url(region).split("/")[-3]
            stored_stamp = re.sub(r"\D", "", book.publications.get("ComputeSavingsPlan", ""))
            if stamp > stored_stamp:
                problems.append(f"{region}: Compute Savings Plan has a newer file ({stamp})")
    return problems
