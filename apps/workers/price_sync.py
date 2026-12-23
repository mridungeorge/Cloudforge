"""Weekly price refresh and daily change check (brief section 10).

    python apps/workers/price_sync.py            refresh every supported cloud and region
    python apps/workers/price_sync.py --fx       refresh the display-currency rate (daily)
    python apps/workers/price_sync.py --check    report newer files and recipes with no SKU
    python apps/workers/price_sync.py --propose OLD --body FILE
        after a refresh, compare with a copy of the catalog taken before it; when a person
        should approve the result, bump the catalog version and write the description

    python apps/workers/price_sync.py --freshness    list price books with a SKU over 8 days old

--check and --freshness exit 2 when there is something to act on.
"""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from cloudforge.catalog.loader import load_catalog  # noqa: E402
from cloudforge.pricing import changes, sync_azure, sync_gcp  # noqa: E402
from cloudforge.pricing.check import check, check_azure, check_gcp  # noqa: E402
from cloudforge.pricing.freshness import stale_books  # noqa: E402
from cloudforge.pricing.fx import fetch_ecb, parse_ecb, write_fx  # noqa: E402
from cloudforge.pricing.models import book_path  # noqa: E402
from cloudforge.pricing.sync_aws import sync, write_book  # noqa: E402


def propose(before_root: Path, body: Path) -> bool:
    catalog = load_catalog(ROOT / "packages" / "catalog")
    before = changes.load_books(before_root / "prices")
    after = changes.load_books(catalog.root / "prices")
    found = changes.compare(before, after)
    now = datetime.now(UTC)
    if not changes.is_needed(before, found, now):
        return False
    designs = sorted(
        (ROOT / "apps" / "api" / "tests" / "golden").glob("*.json"), key=lambda p: p.parts
    )
    totals = changes.sample_totals(catalog, before, after, designs)
    version = changes.bump_version(catalog.root, len(found), now)
    body.write_text(
        f"Catalog {version}.\n\n" + changes.report(found, totals), "utf-8", newline="\n"
    )
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", help="catalog region id; default is all")
    parser.add_argument("--from-dir", type=Path, help="read downloaded files instead of fetching")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--propose", type=Path, help="catalog copy from before the refresh")
    parser.add_argument("--body", type=Path, default=Path("price-changes.md"))
    parser.add_argument("--fx", action="store_true", help="fetch the USD to AUD rate")
    parser.add_argument("--fx-file", type=Path, help="read a downloaded rate file instead")
    parser.add_argument("--freshness", action="store_true", help="NFR-09 monitor")
    parser.add_argument("--cloud", choices=["aws", "azure", "gcp"], help="default is all")
    args = parser.parse_args()
    if args.propose:
        # One line for the workflow to read.
        print(f"needed={str(propose(args.propose, args.body)).lower()}")
        return 0
    catalog = load_catalog(ROOT / "packages" / "catalog")
    names = [args.region] if args.region else [n for n, r in catalog.regions.items() if r.priced]
    clouds = [args.cloud] if args.cloud else ["aws", "azure", "gcp"]
    if args.from_dir and len(clouds) > 1:
        parser.error("--from-dir needs --cloud, because each cloud's files differ")
    if args.fx or args.fx_file:
        body = args.fx_file.read_bytes() if args.fx_file else fetch_ecb()
        rates = parse_ecb(body)
        write_fx(catalog.root, rates)
        print(f"1 USD = {rates.rates['AUD']} AUD on {rates.rate_date}")
        return 0
    if args.freshness:
        stale = stale_books(catalog.root)
        print("\n".join(f"older than 8 days: {s}" for s in stale) or "every price book is fresh")
        return 2 if stale else 0
    if not args.cloud and not sync_gcp.has_key():
        clouds.remove("gcp")
        print(f"Google Cloud prices skipped: {sync_gcp.KEY_NAME} is not set", file=sys.stderr)
    if args.check:
        checks = {"aws": check, "azure": check_azure, "gcp": check_gcp}
        problems = [p for cloud in clouds for p in checks[cloud](catalog, names)]
        print("\n".join(problems) or "prices are current and every recipe matches")
        return 2 if problems else 0
    syncs = {"aws": sync, "azure": sync_azure.sync, "gcp": sync_gcp.sync}
    for cloud in clouds:
        for name in names:
            region = getattr(catalog.regions[name], cloud)
            book = syncs[cloud](catalog.root, region, args.from_dir)
            write_book(book, book_path(catalog.root, cloud, region))
            print(f"{cloud} {region}: {len(book.skus)} prices")
            if cloud == "gcp" and (gone := sync_gcp.missing(catalog.root, book)):
                print("\n".join(f"  not in Google's list: {name}" for name in gone))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
