"""Catalog notes proposed from provider pages: a sentence that says a service in the catalog
is being retired or renamed. Code picks the sentence; a person decides what it means."""

import re
from datetime import UTC, datetime
from pathlib import Path

import yaml

from cloudforge.research.text import candidate_elements

# Longer passages of provider text are not stored.
MAX_QUOTE = 300
MAX_PER_PAGE = 20
_CHANGE = re.compile(
    r"retir(?:e|ed|es|ing|ement)\b|deprecat|end[- ]of[- ](?:support|life|sale)|\brenamed\b|"
    r"\bis now (?:called|known as)\b|no longer (?:available|supported|accept)",
    re.IGNORECASE,
)


def service_names(catalog_root: Path, cloud: str) -> dict[str, str]:
    """Each service name the catalog uses on a cloud, and the kind it belongs to."""
    names: dict[str, str] = {}
    for path in sorted((catalog_root / "kinds").glob("*.yaml"), key=lambda p: p.parts):
        kind = yaml.safe_load(path.read_text("utf-8"))
        service = ((kind.get("clouds") or {}).get(cloud) or {}).get("service", "")
        # "RDS (PostgreSQL, MySQL)" is RDS; "Pub/Sub" is one name.
        plain = re.sub(r"\s*\([^)]*\)", "", service)
        for part in re.split(r"\s+[+/]\s+|\s*,\s*|\s+or\s+", plain):
            if len(part) > 2:
                names.setdefault(part, kind["kind"])
    return names


def retirement_lines(
    body: bytes, url: str, names: dict[str, str], store: Path | None = None
) -> list[tuple[str, str, str]]:
    """(kind, service name, sentence) for each line that names a service and a change to it."""
    found: list[tuple[str, str, str]] = []
    patterns = [(n, re.compile(rf"(?<!\w){re.escape(n)}(?!\w)", re.IGNORECASE)) for n in names]
    for line in candidate_elements(body, url, store):
        if not _CHANGE.search(line):
            continue
        for name, pattern in patterns:
            if pattern.search(line):
                found.append((names[name], name, line[:MAX_QUOTE]))
                break
    return found[:MAX_PER_PAGE]


def add_note(
    catalog_root: Path, *, cloud: str, kind: str, quote: str, url: str, reviewer: str, review: str
) -> Path:
    path = catalog_root / "research" / "notes.yaml"
    data = yaml.safe_load(path.read_text("utf-8")) if path.exists() else None
    notes = (data or {}).get("notes", [])
    notes.append(
        {
            "date": datetime.now(UTC).date().isoformat(),
            "cloud": cloud,
            "kind": kind,
            "quote": quote,
            "url": url,
            "reviewer": reviewer,
            "review": review,
        }
    )
    header = "# Approved notes from provider pages. Written by research_worker.py apply.\n"
    body = yaml.safe_dump({"notes": notes}, sort_keys=False, allow_unicode=True, width=100)
    path.write_text(header + body, "utf-8", newline="\n")
    return path
