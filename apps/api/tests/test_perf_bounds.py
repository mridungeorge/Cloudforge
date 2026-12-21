"""Crafted large inputs must be handled quickly or rejected (security audit, CPU/memory bounds)."""

import time
from collections import OrderedDict
from typing import Any

import pytest
from cloudforge import ratelimit
from cloudforge.ai import export_api as ai_export
from cloudforge.ai.catalog import AiCatalog, load_ai_catalog
from cloudforge.ai.graph import Design
from cloudforge.ai.models import AiIR
from cloudforge.ai.validate import validate_ai
from cloudforge.availability.engine import assess
from cloudforge.blueprint import pdf
from cloudforge.blueprint.archify import LayoutError, _rows
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.review.rules import RULES, Facts
from pydantic import ValidationError

from .conftest import ROOT, read_fixture


@pytest.fixture(scope="module")
def ai_catalog() -> AiCatalog:
    return load_ai_catalog(ROOT / "packages" / "catalog")


def _ai_chain(entries: int, chain: int, extra_edges: int) -> dict[str, Any]:
    base: dict[str, Any] = read_fixture("ai/rag_chatbot.json")
    nodes = [{"id": f"e{i}", "kind": "api_endpoint", "name": f"E{i}"} for i in range(entries)]
    nodes += [{"id": f"a{i}", "kind": "agent_loop", "name": f"A{i}"} for i in range(chain)]
    edges = [{"from": "user", "to": f"e{i}"} for i in range(entries)]
    edges += [{"from": f"e{i}", "to": "a0"} for i in range(entries)]
    edges += [{"from": f"a{i}", "to": f"a{i + 1}"} for i in range(chain - 1)]
    edges += [{"from": f"a{i % chain}", "to": f"a{(i * 7) % chain}"} for i in range(extra_edges)]
    return {**base, "nodes": nodes, "edges": edges, "decisions": []}


def test_graph_walk_is_not_quadratic_per_entry(ai_catalog: AiCatalog) -> None:
    ir = AiIR.model_validate(_ai_chain(100, 400, 1900))
    design = Design(ir, ai_catalog)
    started = time.perf_counter()
    for _ in range(5):
        for entry in design.entries():
            reached = design.reachable(entry.id)
            for n in reached:
                design.is_fallback(n.id)
        design.on_request_path()
    assert time.perf_counter() - started < 1.0
    assert len(design.reachable("e0")) == 401


def test_re13_resolves_function_props_once(catalog: Catalog) -> None:
    base = read_fixture("three_tier.json")
    nodes = [{"id": f"q{i}", "kind": "queue", "name": f"Q{i}"} for i in range(5)]
    nodes += [{"id": f"f{i}", "kind": "function", "name": f"F{i}"} for i in range(995)]
    edges = [
        {"from": f"q{i % 5}", "to": f"f{i % 995}", "protocol": "tcp", "port": 443}
        for i in range(4975)
    ]
    ir = ArchitectureIR.model_validate({**base, "nodes": nodes, "edges": edges, "decisions": []})
    facts = Facts(ir, catalog, None, None)  # type: ignore[arg-type]
    started = time.perf_counter()
    hits = list(RULES["RE13"](facts))
    assert time.perf_counter() - started < 1.0
    assert all(node_id in {f"q{i}" for i in range(5)} for node_id, _, _ in hits)


def test_availability_options_are_capped(catalog: Catalog) -> None:
    doc = read_fixture("three_tier.json")
    nodes = [n for n in doc["nodes"] if n["id"] not in ("web", "db")]
    edges = [doc["edges"][0]]
    for i in range(100):
        nodes.append(
            {
                "id": f"w{i}",
                "kind": "vm_group",
                "name": f"W{i}",
                "parent": "app_subnets",
                "props": {"vcpu": 2, "memory_gb": 4, "min_instances": 1, "max_instances": 2},
            }
        )
        nodes.append(
            {
                "id": f"d{i}",
                "kind": "sql_database",
                "name": f"D{i}",
                "parent": "data_subnets",
                "props": {"engine": "postgresql"},
            }
        )
        edges.append({"from": "alb", "to": f"w{i}", "protocol": "https", "port": 443})
        edges.append({"from": f"w{i}", "to": f"d{i}", "protocol": "tcp", "port": 5432})
    ir = ArchitectureIR.model_validate({**doc, "nodes": nodes, "edges": edges})
    started = time.perf_counter()
    result = assess(ir, catalog)
    assert time.perf_counter() - started < 2.0  # about 6 s before the cap, on a busy machine
    assert result.meets_target is False and result.cheapest_change is not None


def test_dataflow_rows_give_up_quickly_on_an_impossible_layout() -> None:
    a, b, c = ([f"{p}{i}" for i in range(5)] for p in "abc")
    stage = {"internet": 0} | dict.fromkeys(a, 1) | dict.fromkeys(b, 2) | dict.fromkeys(c, 3)
    pairs = [("internet", x) for x in a] + list(zip(a, b, strict=True))
    pairs += list(zip(a, c, strict=True))  # each crosses a full stage, so nothing fits
    started = time.perf_counter()
    with pytest.raises(LayoutError):
        _rows(["internet", *a, *b, *c], stage, pairs)
    assert time.perf_counter() - started < 1.0
    with pytest.raises(LayoutError):  # more nodes in a stage than it has rows
        _rows(["internet", *a, "a5"], stage | {"a5": 1}, [])


def _old_wrap(text: str, size: float, room: float, bold: bool = False) -> list[str]:
    """The wrap from before the fix, to show the new one cuts words in the same places."""
    lines: list[str] = []
    line = ""
    for word in pdf._clean(text).split():
        while pdf.width(word, size, bold) > room:
            cut = len(word)
            while cut > 1 and pdf.width(word[:cut], size, bold) > room:
                cut -= 1
            if line:
                lines.append(line)
                line = ""
            lines.append(word[:cut])
            word = word[cut:]
        candidate = f"{line} {word}" if line else word
        if pdf.width(candidate, size, bold) <= room:
            line = candidate
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines or [""]


def test_pdf_wrap_cuts_long_words_in_linear_time() -> None:
    started = time.perf_counter()
    lines = pdf.wrap("W" * 2000 + " end", 8, 12)
    assert time.perf_counter() - started < 1.0
    assert "".join(lines) == "W" * 2000 + "end" and lines[0] == "W"
    for text, room, bold in [
        ("a short line that fits", 400, False),
        ("supercalifragilistic expialidocious words here", 30, True),
        ("x " + "m" * 120 + " tail", 55.5, False),
        ("W", 1, False),
    ]:
        assert pdf.wrap(text, 8, room, bold) == _old_wrap(text, 8, room, bold)


def test_export_store_never_evicts_a_running_job(monkeypatch: pytest.MonkeyPatch) -> None:
    jobs: OrderedDict[str, ai_export._Job] = OrderedDict()
    monkeypatch.setattr(ai_export, "_jobs", jobs)
    for i in range(ai_export.KEPT + 1):
        state = "running" if i < ai_export.MAX_RUNNING else "passed"
        status = ai_export.AiExportStatus(id=f"j{i}", version=1, lens="direct", status=state)
        jobs[status.id] = ai_export._Job(status, "p", {})
    ai_export._trim()
    assert len(jobs) == ai_export.KEPT
    assert [j for j in jobs if jobs[j].status.status == "running"] == ["j0", "j1"]
    assert f"j{ai_export.MAX_RUNNING}" not in jobs  # the oldest finished job went instead


def test_rate_limiter_keys_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ratelimit, "MAX_KEYS", 100)
    limiter = ratelimit.Limiter()
    assert limiter.wait("login:me", 2, 3600, 0.0) == 0
    for i in range(1000):  # an attacker inventing a fresh email each time
        limiter.wait(f"login:x{i}", 2, 3600, 4000.0 + i)
        assert len(limiter._hits) <= 100
    assert "login:me" not in limiter._hits  # expired, so swept
    for i in range(1000):  # keys that are all still live are capped too
        limiter.wait(f"login:y{i}", 2, 3600, 5000.0)
        assert limiter.wait("login:active", 1000, 3600, 5000.0) == 0
    assert len(limiter._hits) <= 100
    assert len(limiter._hits["login:active"]) == 1000  # the busy key kept its count


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["nodes"][5].update(props={f"k{i}": i for i in range(51)}),
        lambda d: d["nodes"][5].update(usage={"blob": "x" * 5000}),
        lambda d: d["nodes"][5].update(overrides={"aws": {"blob": "x" * 5000}}),
        lambda d: d["requirements"].update(compliance=[f"c{i}" for i in range(21)]),
        lambda d: d.update(
            decisions=[
                {"id": "d", "topic": "t", "choice": "c", "why": "w", "alternatives": ["a"] * 21}
            ]
        ),
    ],
)
def test_ir_maps_and_lists_are_bounded(change: Any) -> None:
    doc = read_fixture("three_tier.json")
    ArchitectureIR.model_validate(doc)
    change(doc)
    with pytest.raises(ValidationError):
        ArchitectureIR.model_validate(doc)


def test_ir_document_size_is_bounded() -> None:
    doc = read_fixture("three_tier.json")
    why = "w" * 2000
    doc["nodes"] += [
        {
            "id": f"n{i}",
            "kind": "queue",
            "name": "n" * 200,
            "props": {"note": "x" * 3900},
            "usage": {"note": "y" * 3900},
        }
        for i in range(600)
    ]
    doc["decisions"] = [{"id": f"d{i}", "topic": "t", "choice": "c", "why": why} for i in range(10)]
    with pytest.raises(ValidationError, match="too large"):
        ArchitectureIR.model_validate(doc)


def test_ai_overrides_are_bounded(ai_catalog: AiCatalog) -> None:
    doc = read_fixture("ai/rag_chatbot.json")
    assert validate_ai(AiIR.model_validate(doc), ai_catalog) == []
    doc["nodes"][0]["overrides"] = {"aws": {"model": "m", "blob": "x" * 5000}}
    issues = validate_ai(AiIR.model_validate(doc), ai_catalog)
    assert [i.code for i in issues] == ["invalid_overrides"]
    doc["nodes"][0]["overrides"] = {"direct": {f"k{i}": 1 for i in range(51)}}
    assert [i.code for i in validate_ai(AiIR.model_validate(doc), ai_catalog)] == [
        "invalid_overrides"
    ]


def test_cloud_export_store_never_evicts_a_running_job(monkeypatch: pytest.MonkeyPatch) -> None:
    """Same rule for cloud exports (security audit X-17ccd8f781)."""
    from types import SimpleNamespace

    from cloudforge import export_api as cloud_export

    jobs: OrderedDict[str, Any] = OrderedDict()
    monkeypatch.setattr(cloud_export, "_jobs", jobs)
    for i in range(cloud_export.KEPT + 1):
        state = "running" if i < cloud_export.MAX_RUNNING else "passed"
        jobs[f"j{i}"] = SimpleNamespace(status=SimpleNamespace(status=state))
    cloud_export._trim()
    assert len(jobs) == cloud_export.KEPT
    assert [j for j in jobs if jobs[j].status.status == "running"] == ["j0", "j1"]
    assert f"j{cloud_export.MAX_RUNNING}" not in jobs
