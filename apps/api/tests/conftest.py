import copy
import json
from pathlib import Path
from typing import Any

import pytest
from cloudforge import ratelimit
from cloudforge.catalog.loader import Catalog, load_catalog

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = Path(__file__).parent / "fixtures"


def read_fixture(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return data


@pytest.fixture(scope="session")
def catalog() -> Catalog:
    return load_catalog(ROOT / "packages" / "catalog")


@pytest.fixture
def three_tier() -> dict[str, Any]:
    return copy.deepcopy(read_fixture("three_tier.json"))


@pytest.fixture(autouse=True)
def fresh_rate_limits() -> None:
    """Limits are process-wide; each test starts with none used."""
    ratelimit.limiter.clear()
