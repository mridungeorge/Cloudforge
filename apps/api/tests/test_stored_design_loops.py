"""A stored design with a loop of firewalls hung the pricing engine (audit X-d6fdbd5f1d)."""

import json
import threading
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.main import app, get_store
from cloudforge.pricing.engine import _transfer
from cloudforge.store import Store
from fastapi.testclient import TestClient

from .conftest import ROOT


def looped() -> dict[str, Any]:
    design: dict[str, Any] = json.loads(
        (ROOT / "apps/api/tests/golden/container_platform.json").read_text("utf-8")
    )
    design["nodes"].append({"id": "waf2", "kind": "waf", "name": "WAF 2"})
    design["edges"] = [e for e in design["edges"] if e["from"] != "waf"]
    design["edges"] += [
        {"from": "waf", "to": "waf2", "protocol": "https", "port": 443},
        {"from": "waf2", "to": "waf", "protocol": "https", "port": 443},
    ]
    return design


def test_the_transfer_walk_ends_on_a_loop_of_firewalls(catalog: Catalog) -> None:
    ir = ArchitectureIR.model_validate(looped())
    result: list[Any] = []
    worker = threading.Thread(target=lambda: result.append(_transfer(ir, catalog, Decimal(1))))
    worker.daemon = True
    worker.start()
    worker.join(5)
    assert result, "the walk did not finish"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    store = Store(tmp_path / "loops.db")
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app)
    app.dependency_overrides.pop(get_store, None)


def test_a_new_project_with_a_broken_design_is_refused(client: TestClient) -> None:
    design = looped()
    design["edges"].append({"from": "waf", "to": "nowhere", "protocol": "https", "port": 443})
    response = client.post("/v1/projects", json={"name": "loop", "ir": design})
    assert response.status_code == 422, response.text
