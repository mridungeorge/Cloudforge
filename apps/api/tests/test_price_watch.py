"""The daily price watcher: propose new prices for a person to approve (NFR-09, section 10)."""

import shutil
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path

import yaml
from cloudforge.catalog.loader import Catalog, load_catalog
from cloudforge.generate.stamp import load_upgrades
from cloudforge.pricing.changes import (
    bump_version,
    compare,
    is_needed,
    load_books,
    report,
    sample_totals,
)
from cloudforge.pricing.models import PriceBook, Tier
from cloudforge.pricing.sync_aws import write_book

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = sorted((Path(__file__).parent / "golden").glob("*.json"))


def books(catalog: Catalog) -> dict[str, PriceBook]:
    return load_books(catalog.root / "prices")


def doubled(found: dict[str, PriceBook], key: str) -> dict[str, PriceBook]:
    book = found[key]
    first = book.skus[0]
    changed = first.model_copy(
        update={"tiers": [Tier(start=t.start, usd=t.usd * 2 + D("0.01")) for t in first.tiers]}
    )
    return found | {key: book.model_copy(update={"skus": [changed, *book.skus[1:]]})}


def test_unchanged_prices_give_no_changes(catalog: Catalog) -> None:
    assert compare(books(catalog), books(catalog)) == []


def test_a_large_change_and_a_removed_price_are_flagged(catalog: Catalog) -> None:
    before = books(catalog)
    key = "aws/ap-southeast-2"
    after = doubled(before, key)
    after[key] = after[key].model_copy(update={"skus": after[key].skus[:-1]})
    found = compare(before, after)
    assert len(found) == 2 and all(c.careful for c in found)
    assert {c.after is None for c in found} == {True, False}
    text = report(found, [])
    assert "Check carefully" in text and key in text and "removed" in text


def test_a_proposal_is_made_for_changes_or_before_prices_age(catalog: Catalog) -> None:
    before = books(catalog)
    fetched = min(s.fetched_at for b in before.values() for s in b.skus)
    soon = fetched + timedelta(days=1)
    later = fetched + timedelta(days=5)
    assert not is_needed(before, [], soon)
    assert is_needed(before, [], later)
    assert is_needed(before, compare(before, doubled(before, "azure/australiaeast")), soon)


def test_the_report_shows_what_estimates_do(catalog: Catalog) -> None:
    before = books(catalog)
    rows = sample_totals(catalog, before, doubled(before, "aws/ap-southeast-2"), GOLDEN)
    assert rows and all(row.before > 0 and row.after > 0 for row in rows)
    assert "three_tier" in report([], rows)


def test_the_version_is_bumped_with_a_note(catalog: Catalog, tmp_path: Path) -> None:
    root = tmp_path / "catalog"
    shutil.copytree(catalog.root, root)
    old = catalog.version
    new = bump_version(root, 3, datetime(2026, 1, 2, tzinfo=UTC))
    assert new.rsplit(".", 1)[0] == old.rsplit(".", 1)[0] and new != old
    assert load_catalog(root).version == new
    note = load_upgrades(root)[-1]
    assert note.version == new and "3 changed" in note.notes[0] and "2026-01-02" in note.notes[0]


def test_books_round_trip(catalog: Catalog, tmp_path: Path) -> None:
    for key, book in books(catalog).items():
        write_book(book, tmp_path / f"{key}.json")
    assert load_books(tmp_path) == books(catalog)


def test_the_workflow_checks_daily_and_never_publishes_unreviewed() -> None:
    path = ROOT / ".github" / "workflows" / "price-sync.yml"
    workflow = yaml.safe_load(path.read_text("utf-8"))
    text = path.read_text("utf-8")
    assert workflow[True]["schedule"] == [{"cron": "0 18 * * *"}]  # YAML reads `on` as true
    assert workflow["permissions"] == {"contents": "read"}
    propose = workflow["jobs"]["propose"]
    assert propose["permissions"] == {"contents": "write", "pull-requests": "write"}
    runs = [step.get("run", "") for step in propose["steps"]]
    checks = next(i for i, run in enumerate(runs) if "make test" in run)
    opens = next(i for i, run in enumerate(runs) if "gh pr create" in run)
    assert checks < opens and any("golden" in run for run in runs[:opens])
    assert "git push --force origin bot/prices" in text
    assert "gh pr merge" not in text and "origin main" not in text
