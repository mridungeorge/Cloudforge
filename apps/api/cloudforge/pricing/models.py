"""Price records (the ``price_sku`` model of brief section 10) and the price book."""

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

PriceType = Literal["on_demand", "reserved_1y", "reserved_3y", "savings_1y", "savings_3y"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Tier(_Model):
    start: Decimal
    usd: Decimal


class PriceSku(_Model):
    cloud: Literal["aws", "azure", "gcp"]
    service: str
    sku_id: str
    region: str
    source: Literal["region", "global"] = "region"
    usage: str
    operation: str = ""
    attributes: dict[str, str] = {}
    price_type: PriceType
    unit: str
    tiers: list[Tier]
    effective_date: date
    source_url: str
    fetched_at: datetime


class PriceBook(_Model):
    cloud: Literal["aws", "azure", "gcp"]
    region: str
    fetched_at: datetime
    publications: dict[str, str]
    skus: list[PriceSku]

    def find(
        self,
        service: str,
        usage: str,
        operation: str | None = None,
        attributes: dict[str, str] | None = None,
        source: str = "region",
    ) -> dict[str, PriceSku]:
        """Price types for exactly one SKU. Empty when nothing or more than one SKU matches."""
        found: dict[str, list[PriceSku]] = {}
        for sku in self.skus:
            if (
                sku.service == service
                and sku.usage == usage
                and sku.source == source
                and (operation is None or sku.operation == operation)
                and all(sku.attributes.get(k) == v for k, v in (attributes or {}).items())
            ):
                found.setdefault(sku.price_type, []).append(sku)
        return {kind: skus[0] for kind, skus in found.items() if len(skus) == 1}


def book_path(catalog_root: Path, cloud: str, region: str) -> Path:
    return catalog_root / "prices" / cloud / f"{region}.json"


def load_book(catalog_root: Path, cloud: str, region: str) -> PriceBook | None:
    path = book_path(catalog_root, cloud, region)
    if not path.is_file():
        return None
    return PriceBook.model_validate_json(path.read_text("utf-8"))
