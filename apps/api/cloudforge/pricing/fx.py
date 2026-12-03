"""Display-currency rates (brief section 10): prices are computed in USD and converted with
a dated rate from a named source. With no rate file, nothing is converted."""

import urllib.request
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from pydantic import BaseModel, Field

# The European Central Bank publishes what one euro buys, once each working day.
ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
ECB_SOURCE = "European Central Bank euro reference rates (USD cross rate)"
NS = "{http://www.ecb.int/vocabulary/2002-08-01/eurofxref}"
DISPLAY = ("AUD",)
# Longer than a holiday weekend without a new rate means the sync has stopped.
MAX_AGE = timedelta(days=5)
MAX_BYTES = 100_000
RATE_STEP = Decimal("0.00000001")
CENT = Decimal("0.01")


class FxError(Exception):
    pass


class FxRates(BaseModel):
    base: str = "USD"
    rate_date: date
    source: str = Field(min_length=1)
    source_url: str = Field(pattern=r"^https://")
    fetched_at: datetime
    rates: dict[str, Decimal]  # what one unit of base buys


def convert(amount: Decimal, rate: Decimal) -> Decimal:
    return (amount * rate).quantize(CENT, ROUND_HALF_UP)


def is_stale(rates: FxRates, today: date | None = None) -> bool:
    return (today or datetime.now(UTC).date()) - rates.rate_date > MAX_AGE


def parse_ecb(body: bytes) -> FxRates:
    # No document type is expected, and refusing one rules out entity expansion.
    if len(body) > MAX_BYTES or b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise FxError("not the central bank's daily rate file")
    try:
        root = ET.fromstring(body)
        day = next(c for c in root.iter(f"{NS}Cube") if "time" in c.attrib)
        euro = {c.attrib["currency"]: Decimal(c.attrib["rate"]) for c in day.iter(f"{NS}Cube")
                if "currency" in c.attrib}  # fmt: skip
        if any(not r.is_finite() or r <= 0 for r in (euro["USD"], *(euro[c] for c in DISPLAY))):
            raise FxError("a rate is not a positive number")
        return FxRates(
            rate_date=date.fromisoformat(day.attrib["time"]),
            source=ECB_SOURCE,
            source_url=ECB_URL,
            fetched_at=datetime.now(UTC),
            rates={c: (euro[c] / euro["USD"]).quantize(RATE_STEP, ROUND_HALF_UP) for c in DISPLAY},
        )
    except (ET.ParseError, StopIteration, KeyError, ValueError, InvalidOperation) as error:
        raise FxError(f"could not read the daily rate file: {error!r}") from error


def fetch_ecb() -> bytes:
    request = urllib.request.Request(ECB_URL, headers={"User-Agent": "cloudforge-price-sync"})
    with urllib.request.urlopen(request, timeout=30) as response:  # a fixed https address
        body: bytes = response.read(MAX_BYTES + 1)
    return body


def _path(catalog_root: Path) -> Path:
    return catalog_root / "fx" / "usd.json"


def load_fx(catalog_root: Path) -> FxRates | None:
    path = _path(catalog_root)
    return FxRates.model_validate_json(path.read_text("utf-8")) if path.exists() else None


def write_fx(catalog_root: Path, rates: FxRates) -> Path:
    path = _path(catalog_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(rates.model_dump_json(indent=2) + "\n", "utf-8", newline="\n")
    return path
