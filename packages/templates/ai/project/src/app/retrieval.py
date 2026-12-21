"""Retrieval with an in-memory index, so the wiring runs without any service.

``embed`` is a bag-of-words stand-in. Replace ``embed`` and ``Index`` with your embedding model
and index store; the retriever's settings (top_k, context_tokens, citations) come from the design.

When the design turns on ``access_filter``, a passage goes only to the users named in its
``readers``. A passage added with no readers, or a request with no user, gets nothing.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.design import Design, Node


@dataclass(frozen=True)
class Passage:
    text: str
    source: str
    readers: frozenset[str] = field(default=frozenset(), compare=False)


def embed(text: str) -> Counter[str]:
    return Counter(re.findall(r"[a-z0-9]+", text.lower()))


def _similarity(a: Counter[str], b: Counter[str]) -> float:
    shared = sum(a[word] * b[word] for word in a.keys() & b.keys())
    norm = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return shared / norm if norm else 0.0


class Index:
    def __init__(self) -> None:
        self.rows: list[tuple[Counter[str], Passage]] = []

    def add(self, text: str, source: str, readers: Iterable[str] = ()) -> None:
        self.rows.append((embed(text), Passage(text, source, frozenset(readers))))

    def search(self, query: str, limit: int) -> list[Passage]:
        wanted = embed(query)
        scored = sorted(self.rows, key=lambda row: _similarity(wanted, row[0]), reverse=True)
        return [passage for vector, passage in scored[:limit] if _similarity(wanted, vector) > 0]


def chunk(text: str, chunk_tokens: int, overlap_tokens: int) -> list[str]:
    """Split on words, treating a word as a token. Good enough to exercise the wiring."""
    words = text.split()
    step = max(1, chunk_tokens - overlap_tokens)
    return [" ".join(words[i : i + chunk_tokens]) for i in range(0, len(words), step)]


class Retriever:
    def __init__(self, design: Design, node: Node, indexes: dict[str, Index]) -> None:
        self.node = node
        stores = design.callees(node.id, "vector_index", "keyword_index")
        self.indexes = [indexes[s.id] for s in stores]
        rerankers = design.callees(node.id, "reranker")
        self.top_n = int(rerankers[0].props["top_n"]) if rerankers else None

    def search(self, query: str, user: str = "") -> list[Passage]:
        """Passages for the query; with the access filter on, only those ``user`` may read."""
        filtered = bool(self.node.props.get("access_filter", False))
        found: list[Passage] = []
        for index in self.indexes:
            found += [
                p
                for p in index.search(query, int(self.node.props["top_k"]))
                if p not in found and (not filtered or (user and user in p.readers))
            ]
        if self.top_n is not None:  # the stand-in reranker keeps the best-scoring passages
            found = found[: self.top_n]
        budget = int(self.node.props["context_tokens"])
        kept: list[Passage] = []
        for passage in found:
            budget -= len(passage.text.split())
            if budget < 0:
                break
            kept.append(passage)
        return kept
