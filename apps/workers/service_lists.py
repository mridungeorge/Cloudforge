"""Refresh the list of every service each cloud offers, from the provider's public page.

    python apps/workers/service_lists.py            all three clouds
    python apps/workers/service_lists.py aws gcp    only these

No key is needed. Review the diff: a person commits the change and bumps the catalog version.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from cloudforge.catalog import services  # noqa: E402


def main(clouds: list[str]) -> None:
    for cloud in clouds:
        found = services.FETCHERS[cloud]()
        path = services.write_list(ROOT / "packages" / "catalog", cloud, found)
        print(f"{cloud}: {len(found)} services -> {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1:] or list(services.FETCHERS))
