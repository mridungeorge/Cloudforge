"""One pass over the sources: fetch, extract, compare, and open review items. Writes no catalog."""

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from cloudforge.llm.client import LLMClient, LLMError
from cloudforge.research.extract import extract
from cloudforge.research.fetch import Fetcher, Page
from cloudforge.research.notes import retirement_lines
from cloudforge.research.queue import Queue, Review
from cloudforge.research.sources import Source


@dataclass
class Report:
    checked: int = 0
    unchanged: int = 0
    unreachable: list[str] = field(default_factory=list)
    opened: list[Review] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def check_source(
    source: Source, fetcher: Fetcher, queue: Queue, client: LLMClient | None, report: Report
) -> None:
    previous = queue.last_hash(source.url)
    page = fetcher.fetch(source.url)
    report.checked += 1
    processed = False
    try:
        processed = _handle(source, page, previous, queue, client, report, fetcher.selectors)
    finally:
        queue.record_page(
            source.url, page.fetched_at, page.status, page.sha256, page.note, processed
        )


def _open(report: Report, review: Review | None) -> None:
    if review:
        report.opened.append(review)


def _handle(
    source: Source,
    page: Page,
    previous: str,
    queue: Queue,
    client: LLMClient | None,
    report: Report,
    store: Path | None = None,
) -> bool:
    """Act on one fetched page. Returns whether it was fully read."""
    if not page.ok:
        report.unreachable.append(f"{source.url}: {page.note}")
        _open(report, queue.propose(
            kind="unreachable", source_id=source.id, url=source.url, cloud=source.cloud,
            new=page.note,
        ))  # fmt: skip
        return False
    if previous == page.sha256:
        report.unchanged += 1
        return True
    if source.scan:
        found = retirement_lines(page.body, source.url, dict(source.names), store)
        for kind, _, line in found:
            _open(report, queue.propose(
                kind="catalog_note", source_id=source.id, url=source.url, cloud=source.cloud,
                service=kind, new=line, quote=line, sha256=page.sha256, once=True,
            ))  # fmt: skip
    if source.kind == "library":
        if previous:  # the first fetch only sets the baseline
            _open(report, queue.propose(
                kind="library", source_id=source.id, url=source.url,
                service=", ".join(source.entries)[:300], old=previous, new=page.sha256,
                quote=source.note, sha256=page.sha256,
            ))  # fmt: skip
        return True
    if source.kind == "page":
        if previous:  # the first fetch only sets the baseline
            _open(report, queue.propose(
                kind="page_changed", source_id=source.id, url=source.url, old=previous,
                new=page.sha256, quote=source.note, sha256=page.sha256,
            ))  # fmt: skip
        return True
    if client is None:
        report.errors.append(f"{source.url}: changed, but no model is configured to read it")
        return False
    try:
        result = extract(client, source, page.body, store)
    except LLMError as error:
        report.errors.append(f"{source.url}: {error}")
        return False
    if result.turn:
        t = result.turn
        queue.log_call(
            "research_extract", t.model, result.prompt_version, t.input_tokens, t.output_tokens,
            t.cost_usd,
        )  # fmt: skip
    report.rejected += [f"{source.url}: {r}" for r in result.rejected]
    current = {s.key: Decimal(s.pct) for s in source.services}
    for fact in result.facts:
        if fact.value != current[fact.service]:
            _open(report, queue.propose(
                kind="sla", source_id=source.id, url=source.url, cloud=source.cloud,
                service=fact.service, old=str(current[fact.service]), new=str(fact.value),
                quote=fact.quote, sha256=page.sha256,
            ))  # fmt: skip
    return True


def run(
    sources: tuple[Source, ...], fetcher: Fetcher, queue: Queue, client: LLMClient | None
) -> Report:
    report = Report()
    try:
        for source in sources:
            check_source(source, fetcher, queue, client, report)
    finally:
        fetcher.close()
    return report
