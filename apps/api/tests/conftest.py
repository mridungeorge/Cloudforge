import copy
import json
from pathlib import Path
from typing import Any

import pytest
from cloudforge import auth, ratelimit
from cloudforge.catalog.loader import Catalog, load_catalog
from cloudforge.main import app
from cloudforge.projects_store import StoreDep
from cloudforge.store import Store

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


async def _stand_in(store: StoreDep) -> auth.User:
    """Most tests are not about sign-in. This account is real in whatever store the test uses."""
    assert isinstance(store, Store)
    found = store.user_by_email("tester@example.com")
    user_id = found["id"] if found else store.add_user("tester@example.com", "unused$00")
    return auth.User(id=user_id, email="tester@example.com")


@pytest.fixture(autouse=True)
def signed_in() -> None:
    app.dependency_overrides[auth.current_user] = _stand_in
