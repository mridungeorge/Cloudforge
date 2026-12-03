"""Non-functional checks that can run in CI. Covers NFR-03, NFR-04 and NFR-12.

Timings are measured in-process, so they leave out the network; they catch an engine or route
that has become slow, not a slow deployment.
"""

import json
import logging
import math
import re
import time
from pathlib import Path

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.engines_api import price_book
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.ops import AddNode, apply_ops
from cloudforge.main import app
from cloudforge.review.engine import evaluate_design
from cloudforge.supabase import SupabaseStore
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = Path(__file__).parent / "golden"


def p95(samples: list[float]) -> float:
    ordered = sorted(samples)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


def hundred_nodes(catalog: Catalog) -> ArchitectureIR:
    ir = ArchitectureIR.model_validate_json((GOLDEN / "three_tier.json").read_text("utf-8"))
    extra = 100 - len(ir.nodes)
    ops = [AddNode(op="add_node", kind="queue", name=f"Queue {i}") for i in range(extra)]
    grown = apply_ops(ir, ops, catalog)
    assert len(grown.nodes) == 100
    return grown


def test_engines_recompute_a_hundred_node_design_quickly(catalog: Catalog) -> None:
    """NFR-04: p95 under 500 ms for 100 nodes."""
    ir = hundred_nodes(catalog)
    book = price_book(ir, catalog)
    evaluate_design(ir, catalog, book)  # warm the caches, as a running API has
    samples = []
    for _ in range(20):
        started = time.perf_counter()
        evaluate_design(ir, catalog, book)
        samples.append(time.perf_counter() - started)
    assert p95(samples) < 0.5, f"p95 {p95(samples):.3f} s"


def test_non_ai_routes_answer_quickly() -> None:
    """NFR-03: p95 under 300 ms for the non-AI routes the canvas calls on every edit."""
    client = TestClient(app)
    ir = json.loads((GOLDEN / "three_tier.json").read_text("utf-8"))
    pid = client.post("/v1/projects", json={"name": "speed", "ir": ir}).json()["id"]
    calls = [
        ("GET", f"/v1/projects/{pid}", None),
        ("POST", "/v1/ir/validate", ir),
        ("POST", "/v1/engines/evaluate", ir),
        ("GET", "/v1/catalog", None),
    ]
    for method, path, body in calls:  # warm up
        client.request(method, path, json=body)
    samples = []
    for _ in range(10):
        for method, path, body in calls:
            started = time.perf_counter()
            assert client.request(method, path, json=body).status_code == 200
            samples.append(time.perf_counter() - started)
    assert p95(samples) < 0.3, f"p95 {p95(samples):.3f} s"


def test_the_web_app_never_holds_the_service_key() -> None:
    """NFR-12: the Supabase service key is held only by the API and workers."""
    web = ROOT / "apps" / "web"
    sources = [
        p
        for p in web.rglob("*")
        if p.suffix in {".ts", ".tsx", ".js", ".mjs", ".json"}
        and not {"node_modules", ".next"} & set(p.parts)
    ]
    assert sources
    pattern = re.compile(r"SERVICE_(ROLE_)?KEY|service_role", re.IGNORECASE)
    leaks = [str(p.relative_to(ROOT)) for p in sources if pattern.search(p.read_text("utf-8"))]
    assert leaks == []


def test_every_service_key_use_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    """NFR-12: each request made with the service key leaves a log line, without its values."""
    store = SupabaseStore("http://127.0.0.1:1", "anon", "service-placeholder")
    sent: list[tuple[str, str, str]] = []

    def send(method: str, path: str, key: str, *rest: object) -> list[object]:
        sent.append((method, path, key))
        return []

    store._http.send = send  # type: ignore[method-assign,assignment]
    with caplog.at_level(logging.INFO, logger="cloudforge.service_key"):
        store.calls_since("2026-01-01T00:00:00Z")
        store.delete_user("user-1")
    service_uses = [s for s in sent if s[2] == "service-placeholder"]
    lines = [r.getMessage() for r in caplog.records if r.name == "cloudforge.service_key"]
    assert service_uses and len(lines) == len(service_uses)
    assert all("2026-01-01" not in line and "placeholder" not in line for line in lines)
