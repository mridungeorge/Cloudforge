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
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Literal

import httpx
import yaml
from pydantic import BaseModel, ConfigDict, Field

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
    summary: str = ""
    """What it does: the first sentence the provider writes about it, on the same page."""
    aliases: list[str] = Field(default_factory=list)
    """Short and earlier names people type. Search only."""
    hidden: bool = False
    """Not offered for new parts; a design that already names it still opens."""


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
    """The text of each wanted element, in order, with the links and the paragraph after it."""

    def __init__(self, tags: set[str]) -> None:
        super().__init__()
        self.tags = tags
        self.found: list[dict[str, Any]] = []
        self._open: dict[str, Any] | None = None
        self._ended = False  # the paragraph after the last element is complete

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag in self.tags and self._open is None:
            self._open = {"tag": tag, "id": values.get("id"), "text": "", "links": [], "body": ""}
            self._ended = False
        elif tag == "a" and self.found and values.get("href"):
            self.found[-1]["links"].append(values["href"])

    def handle_data(self, data: str) -> None:
        if self._open is not None:
            self._open["text"] += data
        elif self.found and data.strip():
            self.found[-1].setdefault("after", data.strip())
        if self._open is None and self.found and not self._ended:
            self.found[-1]["body"] += data

    def handle_endtag(self, tag: str) -> None:
        if self._open is not None and tag == self._open["tag"]:
            self._open["text"] = " ".join(self._open["text"].split())
            self.found.append(self._open)
            self._open = None
        elif self._open is None and tag in ("p", "li") and self.found:
            self._ended = self._ended or bool(self.found[-1]["body"].strip(" :\n"))


def _texts(page: str, *tags: str) -> list[dict[str, Any]]:
    parser = _Texts(set(tags))
    parser.feed(page)
    return parser.found


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


_SENTENCE = re.compile(r"^.+?[.!?](?=\s|$)")
_SUMMARY = 240


def _summary(body: str) -> str:
    """The first sentence of the paragraph, or nothing when it is not one."""
    text = " ".join(body.split()).lstrip(": ")
    match = _SENTENCE.match(text)
    sentence = match[0] if match else text
    if len(sentence) > _SUMMARY:
        sentence = sentence[:_SUMMARY].rsplit(" ", 1)[0].rstrip(",;:") + "\u2026"
    return sentence if len(sentence.split()) > 3 else ""


def _collect(rows: list[tuple[str, str, str, str]]) -> list[ProviderService]:
    """One entry per service: the first category a provider lists it under wins."""
    found: dict[str, ProviderService] = {}
    for name, category, url, body in rows:
        if key := _slug(name):
            service = ProviderService(
                id=key, name=name, category=category, url=url, summary=_summary(body)
            )
            found.setdefault(key, service)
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
            rows.append((h["text"], category, f"{AWS_ROOT}{href}{anchor}", h["body"]))
    return _collect(rows)


def azure_services(fetch: Fetch = _get) -> list[ProviderService]:
    rows, category = [], ""
    for h in _texts(fetch(AZURE_PRODUCTS), "h2", "h3"):
        if h["tag"] == "h2":
            category = h["text"]
            continue
        product = next((u for u in h["links"] if "/products/" in u), None)
        if product and category:
            rows.append((h["text"], category, product, h["body"]))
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
            rows.append((h["text"].strip("*:. "), category, GCP_SUMMARY, h["body"]))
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
    text = json.dumps(body.model_dump(exclude_defaults=True), indent=1, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")
    return path


def load_supported(root: Path) -> dict[str, dict[str, str]]:
    """Per cloud, the services a neutral kind already deploys: service id to kind."""
    text = (root / "services" / "supported.yaml").read_text(encoding="utf-8")
    data: dict[str, dict[str, str]] = yaml.safe_load(text)
    return data


class Curated(BaseModel):
    """A person's corrections to the lists (services/curated.yaml)."""

    model_config = ConfigDict(extra="forbid", strict=True)

    checked: str
    hidden: dict[str, list[str]]
    added: dict[str, list[ProviderService]]
    aliases: dict[str, dict[str, list[str]]]


_FORMERLY = re.compile(r"\s*\(formerly (?P<old>.+)\)$")


def _curate(service: ProviderService, hidden: set[str], also: list[str]) -> ProviderService:
    """The current name on its own; the earlier one, which the provider appends, helps search."""
    aliases = list(also)
    if match := _FORMERLY.search(service.name):
        aliases.append(match["old"])
    return service.model_copy(
        update={
            "name": _FORMERLY.sub("", service.name),
            "aliases": aliases,
            "hidden": service.id in hidden,
        }
    )


class Need(BaseModel):
    """Something people need, and the services that meet it on each cloud, closest first."""

    model_config = ConfigDict(extra="forbid", strict=True)

    id: str
    title: str
    what: str
    aws: list[str]
    azure: list[str]
    gcp: list[str]
    kind: str | None = None
    """The supported part that meets it, with Terraform."""


class NeedsFile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    checked: str
    needs: list[Need]


@lru_cache
def load_needs(root: Path) -> list[Need]:
    text = (root / "services" / "needs.yaml").read_text(encoding="utf-8")
    return NeedsFile.model_validate(yaml.safe_load(text)).needs


def load_lists(root: Path) -> dict[str, ServiceList]:
    folder = root / "services"
    fixes = Curated.model_validate(
        yaml.safe_load((folder / "curated.yaml").read_text(encoding="utf-8"))
    )
    lists = {}
    for cloud in SOURCES:
        listed = ServiceList.model_validate_json(
            (folder / f"{cloud}.json").read_text(encoding="utf-8")
        )
        entries = [*listed.services, *fixes.added[cloud]]
        known = [s.id for s in entries]
        named = {*fixes.hidden[cloud], *fixes.aliases[cloud]}
        if len(known) != len(set(known)) or not named <= set(known):
            raise ValueError(f"curated.yaml: {cloud} repeats or names an unknown service")
        hidden = set(fixes.hidden[cloud])
        services = [_curate(s, hidden, fixes.aliases[cloud].get(s.id, [])) for s in entries]
        services.sort(key=lambda s: (s.category.lower(), s.name.lower()))
        lists[cloud] = listed.model_copy(update={"services": services})
    return lists
