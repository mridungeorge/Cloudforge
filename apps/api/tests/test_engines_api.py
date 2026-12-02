"""Cost, availability and review over the API."""

import json
from pathlib import Path
from typing import Any

from cloudforge.main import app
from fastapi.testclient import TestClient

client = TestClient(app)
GOLDEN = Path(__file__).parent / "golden"


def design(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((GOLDEN / f"{name}.json").read_text("utf-8"))
    return data


def test_evaluate_returns_cost_availability_and_review() -> None:
    response = client.post("/v1/engines/evaluate", json=design("three_tier"))
    assert response.status_code == 200
    body = response.json()
    assert body["cost"]["currency"] == "USD"
    assert body["cost"]["label"].startswith("list-price estimate")
    assert float(body["cost"]["totals"]["on_demand"]) > 0
    assert body["availability"]["composite_pct"]
    assert body["review"]["findings"]


def test_invalid_design_is_refused() -> None:
    doc = design("three_tier")
    doc["edges"][0]["to"] = "db"
    assert client.post("/v1/engines/evaluate", json=doc).status_code == 422
