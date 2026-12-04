"""Reading the text of a fetched page. The page is data.

With a selector store (the worker passes one), the page's main content element is saved by
Scrapling's adaptive selectors the first time it is found. When a provider redesigns the page
and the selector no longer matches, Scrapling relocates the element most like the saved one, so
extraction keeps reading the same part of the page (brief section 16). Without a store, or when
nothing is found either way, the whole page is read.
"""

import hashlib
import re
from pathlib import Path
from typing import Any

from scrapling.parser import Selector

_SPACE = re.compile(r"\s+")
LINES = "p, li, tr, h1, h2, h3, h4, dt, dd, caption"
MAIN = "main, article, [role=main]"


def normalise(text: str) -> str:
    return _SPACE.sub(" ", text).strip()


def _identifier(url: str) -> str:
    return "main-" + hashlib.sha256(url.encode()).hexdigest()[:16]


def _content(body: bytes, url: str, store: Path | None) -> Any:
    """The element to read lines from: the saved or relocated main content, else the page."""
    if store is None:
        return Selector(content=body, url=url)
    from scrapling.core.storage import SQLiteStorageSystem

    store.parent.mkdir(parents=True, exist_ok=True)
    page = Selector(
        content=body,
        url=url,
        adaptive=True,
        storage=SQLiteStorageSystem,
        storage_args={"storage_file": str(store), "url": url},
    )
    key = _identifier(url)
    found = page.css(MAIN, identifier=key, auto_save=True)
    if not found:  # the layout changed: find the element most like the one saved before
        found = page.css(MAIN, identifier=key, adaptive=True)
    return found[0] if found else page


def candidate_elements(body: bytes, url: str, store: Path | None = None) -> list[str]:
    """The text of each paragraph-like element, once each, without very long ones."""
    lines: dict[str, None] = {}
    for element in _content(body, url, store).css(LINES):
        line = normalise(str(element.get_all_text(separator=" ", strip=True)))
        if line and len(line) <= 600:
            lines[line] = None
    return list(lines)
