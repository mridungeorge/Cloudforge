"""requirements_extract: a prompt chain over pasted briefs and RFPs (FR-03).

A long brief is read in parts, one call each, and the parts are merged in code. Every field the
model fills must carry a sentence copied from the brief; a field whose quote is not in the brief,
or whose number is not in its quote, is dropped. The result is a proposal: the user applies it.
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from cloudforge.assist import data, strict, system
from cloudforge.ir.models import ArchitectureIR, Requirements
from cloudforge.llm.client import LLMClient, Turn
from cloudforge.llm.config import TaskName

TASK: TaskName = "requirements_extract"
PART_CHARS = 12_000
MAX_PARTS = 8


def _nullable(schema: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": [schema, {"type": "null"}]}


def _choices(name: str) -> list[str]:
    annotation = Requirements.model_fields[name].annotation
    return [a for a in getattr(annotation, "__args__", ()) for a in getattr(a, "__args__", ())]


_NUMBER = {"type": "number"}
_INTEGER = {"type": "integer"}
FIELDS: dict[str, dict[str, Any]] = {
    "workload_type": {"type": "string", "enum": _choices("workload_type")},
    "users_peak_concurrent": _INTEGER,
    "requests_per_second_peak": _INTEGER,
    "data_size_gb": _INTEGER,
    "availability_target_pct": _NUMBER,
    "rto_minutes": _INTEGER,
    "rpo_minutes": _INTEGER,
    "data_classification": {"type": "string", "enum": _choices("data_classification")},
    "data_residency": {"type": "string"},
    "budget_monthly_usd": _NUMBER,
    "team_ops_maturity": {"type": "string", "enum": _choices("team_ops_maturity")},
}
SCHEMA = strict(
    {name: _nullable(spec) for name, spec in FIELDS.items()}
    | {
        "evidence": {
            "type": "array",
            "items": strict(
                {"field": {"type": "string", "enum": list(FIELDS)}, "quote": {"type": "string"}}
            ),
        },
        "unplaced": {"type": "array", "items": {"type": "string"}},
    }
)


@dataclass
class Extraction:
    patch: dict[str, Any] = field(default_factory=dict)
    evidence: dict[str, str] = field(default_factory=dict)
    rejected: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    unplaced: list[str] = field(default_factory=list)
    turns: list[Turn] = field(default_factory=list)
    prompt_version: str = ""


def _normal(text: str) -> str:
    return " ".join(text.split()).lower()


def _parts(brief: str) -> list[str]:
    """Split at paragraph breaks into parts of at most PART_CHARS characters."""
    parts: list[str] = []
    current = ""
    for paragraph in re.split(r"\n\s*\n", brief):
        while len(paragraph) > PART_CHARS:
            parts.append(paragraph[:PART_CHARS])
            paragraph = paragraph[PART_CHARS:]
        if current and len(current) + len(paragraph) + 2 > PART_CHARS:
            parts.append(current)
            current = ""
        current = f"{current}\n\n{paragraph}" if current else paragraph
    if current.strip():
        parts.append(current)
    return parts[:MAX_PARTS]


def _numbers(text: str) -> set[Decimal]:
    found = set()
    for raw in re.findall(r"\d[\d,]*(?:\.\d+)?", text):
        try:
            found.add(Decimal(raw.replace(",", "")))
        except InvalidOperation:
            continue
    return found


def _supported(value: Any, quote: str, part: str) -> bool:
    if not quote.strip() or _normal(quote) not in _normal(part):
        return False
    if isinstance(value, bool):
        return False
    if isinstance(value, int | float):
        return Decimal(str(value)) in _numbers(quote)
    if isinstance(value, str) and value not in _ENUM_VALUES:
        return _normal(value) in _normal(quote)  # free text such as data residency
    return True


_ENUM_VALUES = {v for spec in FIELDS.values() for v in spec.get("enum", [])}


def _valid(name: str, value: Any) -> bool:
    try:
        Requirements.model_validate({name: value})
    except ValidationError:
        return False
    return True


def extract(llm: LLMClient, brief: str) -> Extraction:
    blocks, version = system(TASK)
    out = Extraction(prompt_version=version)
    for part in _parts(brief):
        found, turn = llm.structured(
            TASK,
            system=blocks,
            messages=[{"role": "user", "content": data("document", part, source="pasted brief")}],
            schema=SCHEMA,
        )
        out.turns.append(turn)
        quotes = {
            str(e.get("field")): str(e.get("quote", ""))
            for e in found.get("evidence", [])
            if isinstance(e, dict)
        }
        for name in FIELDS:
            value = found.get(name)
            if value is None:
                continue
            quote = quotes.get(name, "")
            if not (_supported(value, quote, part) and _valid(name, value)):
                if name not in out.rejected and name not in out.patch:
                    out.rejected.append(name)
                continue
            if name in out.patch:
                if out.patch[name] != value:
                    out.conflicts.append(
                        f"{name}: the brief says both {out.patch[name]!r} and {value!r}; "
                        f"kept the first. Check: {quote!r}"
                    )
                continue
            out.patch[name] = value
            out.evidence[name] = quote
            if name in out.rejected:
                out.rejected.remove(name)
        out.unplaced += [str(u)[:200] for u in found.get("unplaced", []) if str(u).strip()]
    return out


def apply(ir: ArchitectureIR, patch: dict[str, Any]) -> ArchitectureIR:
    """The design with the accepted fields set; everything else is unchanged."""
    current = ir.requirements.model_dump(mode="json")
    requirements = Requirements.model_validate(current | patch)
    return ir.model_copy(update={"requirements": requirements})
