"""Retrieval for catalog_search (brief section 17). Covers FR-11 and NFR-15."""

import json

from cloudforge.agent.tools import Workspace
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR, Placement, Project
from cloudforge.retrieval import index, search


def test_passages_come_from_every_source_with_links(catalog: Catalog) -> None:
    passages = index(catalog)
    sources = {p.source for p in passages}
    assert {"library", "pattern", "kind"} <= sources
    library = [p for p in passages if p.source == "library"]
    assert all(p.links for p in library)
    assert all(link.startswith("https://") for p in library for link in p.links)


def test_the_best_passage_answers_the_question(catalog: Catalog) -> None:
    top = search(catalog, "retry storm with exponential backoff and jitter")[0]
    assert top.ref == "retries_with_backoff"
    top = search(catalog, "ransomware deleted our backups")[0]
    assert top.ref == "immutable_backups"
    top = search(catalog, "dead letter queue for poison messages")[0]
    assert top.ref == "dead_letter_queues"


def test_search_is_deterministic_and_bounded(catalog: Catalog) -> None:
    first = search(catalog, "cache", limit=2)
    assert len(first) == 2
    assert [p.id for p in first] == [p.id for p in search(catalog, "cache", limit=2)]
    assert search(catalog, "zzzz qqqq") == []


def test_catalog_search_returns_passages(catalog: Catalog) -> None:
    ir = ArchitectureIR(
        schema_version="1.0",
        project=Project(name="t", environment="prod", owner="me"),
        placement=Placement(primary_region="au_east"),
    )
    found = Workspace(ir, catalog).run("catalog_search", {"query": "circuit breaker"})
    passages = json.loads(found.content)["passages"]
    assert passages[0]["ref"] == "circuit_breaker"
    assert passages[0]["links"] and passages[0]["text"]
