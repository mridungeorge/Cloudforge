"""Cost, availability and review over the API."""

import json
from pathlib import Path
from typing import Any

import pytest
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


def test_the_cloud_lens_changes_prices_and_figures() -> None:
    body = client.post("/v1/engines/evaluate?cloud=azure", json=design("three_tier")).json()
    assert body["cost"]["cloud"] == "azure"
    assert body["availability"]["cloud"] == "azure"
    assert body["cost"]["complete"]
    gcp = client.post("/v1/engines/evaluate?cloud=gcp", json=design("three_tier")).json()
    assert gcp["cost"]["cloud"] == "gcp" and gcp["cost"]["complete"]
    assert gcp["availability"]["cloud"] == "gcp"
    assert gcp["availability"]["composite_pct"] == "99.820"
    refused = client.post("/v1/engines/evaluate?cloud=oracle", json=design("three_tier"))
    assert refused.status_code == 422


def test_compare_gives_each_cloud_and_says_why_prices_are_missing() -> None:
    body = client.post("/v1/engines/compare", json=design("three_tier")).json()
    assert set(body["clouds"]) == {"aws", "azure", "gcp"}
    totals = {c: v["cost"]["totals"]["on_demand"] for c, v in body["clouds"].items() if v["cost"]}
    assert set(totals) == {"aws", "azure", "gcp"}
    assert len(set(totals.values())) == 3
    assert body["clouds"]["gcp"]["availability"]["composite_pct"] == "99.820"
    assert body["unavailable"] == {}
    abroad = design("three_tier")
    abroad["placement"]["primary_region"] = "sg_central"
    body = client.post("/v1/engines/compare", json=abroad).json()
    assert "no price book for this region" in body["unavailable"]["gcp"]


def test_engine_runs_are_limited_per_person(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each run can take seconds of CPU on the shared API (security audit follow-up)."""
    monkeypatch.setenv("CLOUDFORGE_ENGINE_RUNS_PER_HOUR", "2")
    doc = design("three_tier")
    assert client.post("/v1/engines/evaluate", json=doc).status_code == 200
    assert client.post("/v1/engines/compare", json=doc).status_code == 200
    assert client.post("/v1/engines/evaluate", json=doc).status_code == 429
