"""Every service each cloud offers, read from the provider's own public list.

These lists let a design name any provider service, beyond the neutral kinds the engines fully
support. A name comes only from the provider's page, never from a model or from memory, and each
service keeps the category its provider files it under:

- AWS: the "Overview of Amazon Web Services" whitepaper, one page per category.
- Azure: the Azure products page.
- Google Cloud: the Google Cloud Platform Services Summary, which defines what Google itself
  sells as a service, so Marketplace software never appears.

None needs a key. Each list is written to ``<catalog>/services/<cloud>.json``.
"""

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Literal

import httpx
import yaml
from pydantic import BaseModel, ConfigDict

AWS_ROOT = "https://docs.aws.amazon.com/whitepapers/latest/aws-overview/"
AZURE_PRODUCTS = "https://azure.microsoft.com/en-us/products"
GCP_SUMMARY = "https://cloud.google.com/terms/services"
SOURCES = {"aws": AWS_ROOT, "azure": AZURE_PRODUCTS, "gcp": GCP_SUMMARY}

# Pages of the whitepaper that are not a service category.
_AWS_AFTER = "Accessing AWS services"
_AWS_BEFORE = "Next steps"
# Sections of Google's summary that list software or partner terms, not services.
_GCP_END = "Google Cloud Platform Premium Software"

Fetch = Callable[[str], str]


class ProviderService(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str
    name: str
    category: str
    url: str


class ServiceList(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    cloud: Literal["aws", "azure", "gcp"]
    source: str
    fetched: str
    services: list[ProviderService]


def _get(url: str) -> str:
    response = httpx.get(url, timeout=60, follow_redirects=True)
    response.raise_for_status()
    return response.text


class _Texts(HTMLParser):
    """The text of each wanted element, in order, with the links that follow it."""

    def __init__(self, tags: set[str]) -> None:
        super().__init__()
        self.tags = tags
        self.found: list[dict[str, Any]] = []
        self._open: dict[str, Any] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag in self.tags and self._open is None:
            self._open = {"tag": tag, "id": values.get("id"), "text": "", "links": []}
        elif tag == "a" and self.found and values.get("href"):
            self.found[-1]["links"].append(values["href"])

    def handle_data(self, data: str) -> None:
        if self._open is not None:
            self._open["text"] += data
        elif self.found and data.strip():
            self.found[-1].setdefault("after", data.strip())

    def handle_endtag(self, tag: str) -> None:
        if self._open is not None and tag == self._open["tag"]:
            self._open["text"] = " ".join(self._open["text"].split())
            self.found.append(self._open)
            self._open = None


def _texts(page: str, *tags: str) -> list[dict[str, Any]]:
    parser = _Texts(set(tags))
    parser.feed(page)
    return parser.found


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _collect(rows: list[tuple[str, str, str]]) -> list[ProviderService]:
    """One entry per service: the first category a provider lists it under wins."""
    found: dict[str, ProviderService] = {}
    for name, category, url in rows:
        if key := _slug(name):
            found.setdefault(key, ProviderService(id=key, name=name, category=category, url=url))
    return sorted(found.values(), key=lambda s: (s.category.lower(), s.name.lower()))


def aws_services(fetch: Fetch = _get) -> list[ProviderService]:
    pages = json.loads(fetch(AWS_ROOT + "toc-contents.json"))["contents"]
    flat: list[tuple[str, str]] = []

    def walk(entries: list[dict[str, Any]]) -> None:
        for entry in entries:
            flat.append((entry["title"], entry["href"]))
            walk(entry.get("contents", []))

    walk(pages)
    titles = [title for title, _ in flat]
    rows = []
    for category, href in flat[titles.index(_AWS_AFTER) + 1 : titles.index(_AWS_BEFORE)]:
        page = fetch(AWS_ROOT + href)
        # A page's own table of contents has a heading with no id, and "Compare AWS ..." links to
        # a guide. A category with one service has no sections: its topic list names it instead.
        found = [h for h in _texts(page, "h2") if h["id"] and not h["text"].startswith("Compare ")]
        for h in found or _texts(page, "dt"):
            anchor = f"#{h['id']}" if h["id"] else ""
            rows.append((h["text"], category, f"{AWS_ROOT}{href}{anchor}"))
    return _collect(rows)


def azure_services(fetch: Fetch = _get) -> list[ProviderService]:
    rows, category = [], ""
    for h in _texts(fetch(AZURE_PRODUCTS), "h2", "h3"):
        if h["tag"] == "h2":
            category = h["text"]
            continue
        product = next((u for u in h["links"] if "/products/" in u), None)
        if product and category:
            rows.append((h["text"], category, product))
    return _collect(rows)


def gcp_services(fetch: Fetch = _get) -> list[ProviderService]:
    rows, category = [], ""
    for h in _texts(fetch(GCP_SUMMARY), "h2", "h3", "h4", "b", "strong"):
        if h["tag"].startswith("h"):
            if h["text"] == _GCP_END:
                break
            category = h["text"]
        # A service is written "Name: what it does". Bold text without the colon is a group title.
        elif category and (h["text"].endswith(":") or h.get("after", "").startswith(":")):
            rows.append((h["text"].strip("*:. "), category, GCP_SUMMARY))
    return _collect(rows)


FETCHERS = {"aws": aws_services, "azure": azure_services, "gcp": gcp_services}


def write_list(root: Path, cloud: str, services: list[ProviderService]) -> Path:
    body = ServiceList(
        cloud=cloud,  # type: ignore[arg-type]
        source=SOURCES[cloud],
        fetched=datetime.now(UTC).date().isoformat(),
        services=services,
    )
    path = root / "services" / f"{cloud}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(body.model_dump(), indent=1, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")
    return path


def load_supported(root: Path) -> dict[str, dict[str, str]]:
    """Per cloud, the services a neutral kind already deploys: service id to kind."""
    text = (root / "services" / "supported.yaml").read_text(encoding="utf-8")
    data: dict[str, dict[str, str]] = yaml.safe_load(text)
    return data


def load_lists(root: Path) -> dict[str, ServiceList]:
    return {
        cloud: ServiceList.model_validate_json(
            (root / "services" / f"{cloud}.json").read_text(encoding="utf-8")
        )
        for cloud in SOURCES
    }
