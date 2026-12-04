"""Price freshness (NFR-09): no SKU older than 8 days, and the fetch date is shown."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from cloudforge.pricing.models import PriceBook

MAX_AGE = timedelta(days=8)


def oldest(book: PriceBook) -> datetime:
    """When the oldest SKU in the book was fetched; the book's own date if it has none."""
    return min((s.fetched_at for s in book.skus), default=book.fetched_at)


def is_stale(book: PriceBook, now: datetime | None = None) -> bool:
    return (now or datetime.now(UTC)) - oldest(book) > MAX_AGE


def stale_books(catalog_root: Path, now: datetime | None = None) -> list[str]:
    """Every committed price book with a SKU older than the limit, as catalog-relative paths."""
    out = []
    for path in sorted((catalog_root / "prices").rglob("*.json"), key=lambda p: p.parts):
        book = PriceBook.model_validate_json(path.read_text("utf-8"))
        if is_stale(book, now):
            out.append(path.relative_to(catalog_root).as_posix())
    return out
