"""Find candidate SLA facts on a page.

Selectors pick the lines that mention a percentage. The ``research_extract`` model then names, for
each service, the line that states its SLA. The model only chooses a quote: the figure is read
from that quote by code, and the quote must appear word for word on the page. Fetched text goes
in the user message as data, never in the instructions, and the model has no tools.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from scrapling.parser import Selector

from cloudforge.agent.context import load_prompt
from cloudforge.llm.client import LLMClient, Turn
from cloudforge.research.sources import Service, Source

MAX_LINES = 400
MAX_CHARS = 60_000
_PCT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")
_LESS_THAN = re.compile(r"less\s+than\s+(\d{1,3}(?:\.\d+)?)\s*%", re.IGNORECASE)
_SPACE = re.compile(r"\s+")


def normalise(text: str) -> str:
    return _SPACE.sub(" ", text).strip()


def candidate_lines(body: bytes, url: str) -> list[str]:
    page = Selector(content=body, url=url)
    lines: list[str] = []
    seen: set[str] = set()
    for element in page.css("p, li, tr, h1, h2, h3, h4, dt, dd, caption"):
        line = normalise(str(element.get_all_text(separator=" ", strip=True)))
        if "%" in line and line not in seen and len(line) <= 600:
            seen.add(line)
            lines.append(line)
    kept: list[str] = []
    size = 0
    for line in lines[:MAX_LINES]:
        size += len(line) + 1
        if size > MAX_CHARS:
            break
        kept.append(line)
    return kept


def figure(quote: str, basis: str) -> Decimal | None:
    """The SLA figure a quote states, or None when it is missing or ambiguous."""
    found = _LESS_THAN.findall(quote) if basis == "credit_table" else _PCT.findall(quote)
    values = set()
    for value in found:
        try:
            number = Decimal(value)
        except InvalidOperation:
            continue
        if Decimal(90) <= number <= Decimal(100):
            values.add(number)
    return values.pop() if len(values) == 1 else None


def schema(services: tuple[Service, ...]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "facts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "service": {"type": "string", "enum": [s.key for s in services]},
                        "quote": {"type": "string"},
                    },
                    "required": ["service", "quote"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["facts"],
        "additionalProperties": False,
    }


@dataclass
class Fact:
    service: str
    value: Decimal
    quote: str


@dataclass
class Extraction:
    facts: list[Fact]
    rejected: list[str]
    turn: Turn | None
    prompt_version: str


def extract(client: LLMClient, source: Source, body: bytes) -> Extraction:
    prompt, version = load_prompt("research_extract")
    lines = candidate_lines(body, source.url)
    if not lines:
        return Extraction([], ["no line on the page mentions a percentage"], None, version)
    kinds = {
        "stated": "a figure stated in the text",
        "credit_table": "the threshold below which service credits start",
    }
    services = "\n".join(f"- {s.key}: {s.applies} ({kinds[s.basis]})" for s in source.services)
    numbered = "\n".join(f"{i}: {line}" for i, line in enumerate(lines, 1))
    message = f'<services>\n{services}\n</services>\n<page url="{source.url}">\n{numbered}\n</page>'
    data, turn = client.structured(
        "research_extract",
        system=[{"type": "text", "text": prompt}],
        messages=[{"role": "user", "content": message}],
        schema=schema(source.services),
    )
    page_text = {normalise(line) for line in lines}
    basis = {s.key: s.basis for s in source.services}
    facts: list[Fact] = []
    rejected: list[str] = []
    for item in data.get("facts", []):
        service, quote = str(item.get("service", "")), normalise(str(item.get("quote", "")))
        if service not in basis:
            rejected.append(f"{service}: not a service on this page")
        elif not any(quote and quote in line for line in page_text):
            rejected.append(f"{service}: the quote is not on the page")
        elif (value := figure(quote, basis[service])) is None:
            rejected.append(f"{service}: the quote does not state one figure")
        else:
            facts.append(Fact(service, value, quote))
    # A credit table lists several thresholds; the SLA is the highest one quoted.
    best: dict[str, Fact] = {}
    for fact in facts:
        if fact.service not in best or fact.value > best[fact.service].value:
            best[fact.service] = fact
    return Extraction(list(best.values()), rejected, turn, version)
