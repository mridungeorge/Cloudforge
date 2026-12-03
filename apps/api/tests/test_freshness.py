"""Price freshness: no SKU older than 8 days, and the fetch date is shown. Covers NFR-09."""

from datetime import timedelta
from pathlib import Path

from cloudforge.catalog.loader import Catalog
from cloudforge.engines_api import price_book
from cloudforge.ir.models import ArchitectureIR
from cloudforge.main import app
from cloudforge.pricing.engine import estimate
from cloudforge.pricing.freshness import MAX_AGE, oldest, stale_books
from cloudforge.pricing.models import PriceBook
from fastapi.testclient import TestClient

GOLDEN = Path(__file__).parent / "golden"


def test_an_estimate_carries_its_oldest_fetch_date(catalog: Catalog) -> None:
    ir = ArchitectureIR.model_validate_json((GOLDEN / "three_tier.json").read_text("utf-8"))
    book = price_book(ir, catalog)
    assert book is not None
    found = estimate(ir, catalog, book, with_range=False)
    assert found.prices_fetched_at == oldest(book)
    shown = TestClient(app).post("/v1/engines/evaluate", json=ir.model_dump(mode="json"))
    assert shown.json()["cost"]["prices_fetched_at"]
    assert isinstance(shown.json()["cost"]["prices_stale"], bool)


def test_a_book_is_stale_once_any_sku_is_older_than_eight_days(catalog: Catalog) -> None:
    paths = sorted((catalog.root / "prices").rglob("*.json"))
    assert paths
    for path in paths:
        book = PriceBook.model_validate_json(path.read_text("utf-8"))
        name = path.relative_to(catalog.root).as_posix()
        assert name not in stale_books(catalog.root, oldest(book) + timedelta(days=1))
        assert name in stale_books(catalog.root, oldest(book) + MAX_AGE + timedelta(seconds=1))
