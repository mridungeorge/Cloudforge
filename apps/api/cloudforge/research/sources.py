"""What the worker reads: every SLA page named in sla/*.yaml, plus pages watched for change."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import yaml

from cloudforge.research.notes import service_names


@dataclass(frozen=True)
class Service:
    key: str
    pct: str
    basis: Literal["stated", "credit_table"]
    applies: str


@dataclass(frozen=True)
class Source:
    id: str
    url: str
    kind: Literal["sla", "page", "library"]
    cloud: str = ""
    note: str = ""
    services: tuple[Service, ...] = field(default=())
    entries: tuple[str, ...] = ()  # library entries that cite this page
    scan: bool = False  # look for retirements and renames of catalog services
    names: tuple[tuple[str, str], ...] = ()  # (service name, kind) to look for


@dataclass(frozen=True)
class Settings:
    allowed_hosts: frozenset[str]
    min_seconds_between_requests: float
    user_agent: str
    sources: tuple[Source, ...]


def host_allowed(url: str, allowed: frozenset[str]) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme in ("https", "http") and host in allowed


def _slug(url: str) -> str:
    parts = urlsplit(url)
    path = parts.path.strip("/").replace("/", "-") or "home"
    return f"{parts.hostname}-{path}"[:80]


def sla_file(catalog_root: Path, cloud: str) -> Path:
    return catalog_root / "sla" / f"{cloud}.yaml"


def load_settings(catalog_root: Path) -> Settings:
    data: dict[str, Any] = yaml.safe_load(
        (catalog_root / "research" / "sources.yaml").read_text(encoding="utf-8")
    )
    allowed = frozenset(h.lower() for h in data["allowed_hosts"])
    sources: list[Source] = []
    for path in sorted((catalog_root / "sla").glob("*.yaml"), key=lambda p: p.parts):
        sla = yaml.safe_load(path.read_text(encoding="utf-8"))
        by_url: dict[str, list[Service]] = {}
        for key, entry in sla["services"].items():
            service = Service(key, str(entry["pct"]), entry["basis"], str(entry.get("applies", "")))
            by_url.setdefault(entry["url"], []).append(service)
        for url, services in by_url.items():
            sources.append(
                Source(_slug(url), url, "sla", cloud=sla["cloud"], services=tuple(services))
            )
        # Recovery figures (RPO) cite documentation pages: watched for change, read by a person.
        for key, entry in (sla.get("recovery") or {}).items():
            if isinstance(entry, dict) and entry.get("url") and entry["url"] not in by_url:
                note = f"{sla['cloud']} recovery figure {key}: {entry.get('applies', '')}"
                sources.append(Source(_slug(entry["url"]), entry["url"], "page", note=note))
    for page in data.get("pages", []):
        cloud = page.get("cloud", "")
        scan = bool(page.get("scan_services"))
        names = tuple(service_names(catalog_root, cloud).items()) if scan else ()
        sources.append(
            Source(
                page["id"],
                page["url"],
                "page",
                cloud=cloud,
                note=page.get("note", ""),
                scan=scan,
                names=names,
            )  # fmt: skip
        )
    # Pages the principles library cites: a change means an entry may need rewording.
    library = catalog_root / "library" / "principles.yaml"
    if library.exists():
        content = yaml.safe_load(library.read_text(encoding="utf-8"))
        for link in content.get("links", {}).values():
            note = f"principles library source: {link['title']}"
            cited = tuple(
                entry["id"]
                for entry in content.get("entries", [])
                if any(item.get("url") == link["url"] for item in entry.get("links", []))
            )
            kind: Literal["library", "page"] = "library" if cited else "page"
            sources.append(Source(_slug(link["url"]), link["url"], kind, note=note, entries=cited))
    unique: dict[str, Source] = {}
    for source in sources:
        unique.setdefault(source.url, source)
    sources = list(unique.values())
    for source in sources:
        if not host_allowed(source.url, allowed):
            raise ValueError(f"{source.id}: {source.url} is not on the allowed host list")
    return Settings(
        allowed_hosts=allowed,
        min_seconds_between_requests=float(data["min_seconds_between_requests"]),
        user_agent=str(data["user_agent"]),
        sources=tuple(sources),
    )
