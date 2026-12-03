"""Search over the principles library, the reference patterns and the kinds' notes.

Brief section 17 asks for pgvector plus BM25, merged and reranked. This is the lexical half: BM25
over passages chunked by section, each with its source links. The vector half needs an
embeddings model, which Anthropic does not offer, so adding one is a dependency to agree first
(DECISIONS.md). Everything here is read from the versioned catalog, so the index is rebuilt
whenever the catalog changes.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from cloudforge.agent.patterns import load_patterns
from cloudforge.catalog.loader import Catalog
from cloudforge.library import _load as load_entries

_K1 = 1.2
_B = 0.75
_STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "our",
        "that",
        "the",
        "this",
        "to",
        "was",
        "we",
        "what",
        "when",
        "with",
        "you",
        "your",
    ]
)


@dataclass(frozen=True)
class Passage:
    id: str
    source: str  # library, pattern or kind
    ref: str  # the entry, pattern or kind it came from
    title: str
    text: str
    links: tuple[str, ...]


def _words(text: str) -> list[str]:
    found = re.findall(r"[a-z0-9]+", text.lower().replace("_", " "))
    return [w.rstrip("s") if len(w) > 3 else w for w in found if w not in _STOP]


def _passages(catalog: Catalog) -> list[Passage]:
    out: list[Passage] = []
    for entry in load_entries(catalog.root):
        links = tuple(link.url for link in entry.links)
        sections = {
            "problem": f"{entry.title}. {entry.problem}",
            "avoid": f"When not to use {entry.title.lower()}: {entry.avoid_when}",
            "impact": f"Cost and complexity of {entry.title.lower()}: {entry.impact.note}",
            "practice": f"{entry.title} in practice: {entry.in_practice}",
            "clouds": f"{entry.title} on AWS: {entry.clouds.aws} On Azure: {entry.clouds.azure} "
            f"On Google Cloud: {entry.clouds.gcp}",
        }
        for part, text in sections.items():
            if text.rstrip(": ").endswith("in practice"):
                continue  # an entry with nothing to do by hand
            out.append(Passage(f"{entry.id}:{part}", "library", entry.id, entry.title, text, links))
    for pattern in load_patterns(catalog.root).values():
        text = f"{pattern.title}. {pattern.summary} Use when: {pattern.use_when} " \
               f"Avoid when: {pattern.avoid_when}"  # fmt: skip
        out.append(Passage(f"pattern:{pattern.id}", "pattern", pattern.id, pattern.title, text, ()))
    for kind in catalog.kinds.values():
        if kind.notes:
            out.append(Passage(f"kind:{kind.kind}", "kind", kind.kind, kind.title,
                               f"{kind.title}. {kind.notes}", ()))  # fmt: skip
    return out


class _Index:
    def __init__(self, passages: list[Passage]) -> None:
        self.passages = passages
        self.terms = [Counter(_words(f"{p.title} {p.text}")) for p in passages]
        self.lengths = [sum(t.values()) for t in self.terms]
        self.average = sum(self.lengths) / max(len(self.lengths), 1)
        frequency: Counter[str] = Counter()
        for terms in self.terms:
            frequency.update(terms.keys())
        total = len(passages)
        self.idf = {w: math.log(1 + (total - n + 0.5) / (n + 0.5)) for w, n in frequency.items()}

    def score(self, query: list[str], i: int) -> float:
        terms, length = self.terms[i], self.lengths[i]
        total = 0.0
        for word in query:
            count = terms.get(word, 0)
            if count:
                norm = count * (_K1 + 1) / (count + _K1 * (1 - _B + _B * length / self.average))
                total += self.idf[word] * norm
        return total


# One index per catalog version: the catalog is immutable once loaded.
_built: dict[tuple[Path, str], _Index] = {}


def index(catalog: Catalog) -> list[Passage]:
    return _get(catalog).passages


def _get(catalog: Catalog) -> _Index:
    key = (catalog.root, catalog.version)
    if key not in _built:
        _built[key] = _Index(_passages(catalog))
    return _built[key]


def search(catalog: Catalog, query: str, limit: int = 5) -> list[Passage]:
    """The best passages for a query, at most one per entry, best first."""
    built = _get(catalog)
    words = _words(query)
    scored = sorted(
        ((built.score(words, i), p.id, i) for i, p in enumerate(built.passages)),
        key=lambda item: (-item[0], item[1]),
    )
    found: list[Passage] = []
    seen: set[str] = set()
    for score, _, i in scored:
        if score <= 0 or len(found) >= limit:
            break
        passage = built.passages[i]
        if passage.ref in seen:
            continue
        seen.add(passage.ref)
        found.append(passage)
    return found
