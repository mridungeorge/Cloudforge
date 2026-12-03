"""Reading the text of a fetched page. The page is data."""

import re

from scrapling.parser import Selector

_SPACE = re.compile(r"\s+")


def normalise(text: str) -> str:
    return _SPACE.sub(" ", text).strip()


def candidate_elements(body: bytes, url: str) -> list[str]:
    """The text of each paragraph-like element, once each, without very long ones."""
    page = Selector(content=body, url=url)
    lines: dict[str, None] = {}
    for element in page.css("p, li, tr, h1, h2, h3, h4, dt, dd, caption"):
        line = normalise(str(element.get_all_text(separator=" ", strip=True)))
        if line and len(line) <= 600:
            lines[line] = None
    return list(lines)
