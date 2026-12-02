"""Weekly price refresh and daily change check (brief section 10).

    python apps/workers/price_sync.py            refresh every supported region
    python apps/workers/price_sync.py --check    report newer files and recipes with no SKU

--check exits 2 when there is something to act on.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from cloudforge.catalog.loader import load_catalog  # noqa: E402
from cloudforge.pricing.check import check  # noqa: E402
from cloudforge.pricing.models import book_path  # noqa: E402
from cloudforge.pricing.sync_aws import sync, write_book  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", help="catalog region id; default is all")
    parser.add_argument("--from-dir", type=Path, help="read downloaded files instead of fetching")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    catalog = load_catalog(ROOT / "packages" / "catalog")
    names = [args.region] if args.region else list(catalog.regions)
    if args.check:
        problems = check(catalog, names)
        print("\n".join(problems) or "prices are current and every recipe matches")
        return 2 if problems else 0
    for name in names:
        region = catalog.regions[name].aws
        book = sync(catalog.root, region, args.from_dir)
        write_book(book, book_path(catalog.root, "aws", region))
        print(f"{region}: {len(book.skus)} prices")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
