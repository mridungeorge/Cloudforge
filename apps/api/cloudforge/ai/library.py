"""AI principles library and the learning path behind a design (AFR-12).

An entry is read, previewed and applied in one click. Applying uses the same property changes
as the priority profiles and is always recorded as a decision. The learning path lists, in
curriculum order, the lessons behind a design's components; lesson text is linked, never copied.
"""

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from cloudforge.ai.catalog import AiCatalog
from cloudforge.ai.models import AiIR
from cloudforge.ai.patterns import load_ai_patterns
from cloudforge.ai.priorities import change_ops, check_changes
from cloudforge.catalog.loader import CatalogError
from cloudforge.library import Impact, Link
from cloudforge.priorities import Change, Plan, _Model

AiGroup = Literal["retrieval", "prompting_context", "workflows_agents", "tools_protocols",
                  "evaluation", "safety", "serving_cost"]  # fmt: skip
ALLOWED_LINK_HOSTS = (
    "https://www.anthropic.com/engineering/",
    "https://docs.claude.com/",
    "https://arxiv.org/abs/",
    "https://genai.owasp.org/",
    "https://modelcontextprotocol.io/",
    "https://opentelemetry.io/",
    "https://www.nist.gov/",
    "https://github.com/openbot-hub/openbot",
    "https://github.com/rohitg00/ai-engineering-from-scratch",
)


class AiApplies(_Model):
    changes: list[Change] = Field(min_length=1)


class AiEntry(_Model):
    id: str
    title: str
    group: AiGroup
    problem: str
    avoid_when: str
    impact: Impact
    applies: AiApplies | None = None
    in_practice: str = ""
    lessons: list[str] = Field(min_length=1)
    links: list[Link] = Field(min_length=1)


class AiLibraryFile(_Model):
    credits: list[Link] = Field(min_length=1)
    entries: list[AiEntry]


class Lesson(BaseModel):
    id: str
    phase: str
    title: str
    url: str
    why: list[str]
    """What in the design points at this lesson."""


class LearningPath(BaseModel):
    source: dict[str, Any]
    lessons: list[Lesson]


@lru_cache
def curriculum(root: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((root / "curriculum.yaml").read_text("utf-8"))
    return data


def lesson_url(course: dict[str, Any], lesson_id: str) -> str:
    phase = course["phases"][lesson_id.split("-")[0]]["folder"]
    folder = course["lessons"][lesson_id]["folder"]
    return f"{course['source']['url']}/tree/main/phases/{phase}/{folder}"


@lru_cache
def _load(root: Path) -> AiLibraryFile:
    path = root / "library" / "principles.yaml"
    try:
        file = AiLibraryFile.model_validate(yaml.safe_load(path.read_text("utf-8")))
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise CatalogError(f"{path.name}: {error}") from error
    known = curriculum(root)["lessons"]
    seen: set[str] = set()
    for entry in file.entries:
        if entry.id in seen:
            raise CatalogError(f"library: duplicate entry {entry.id}")
        seen.add(entry.id)
        if unknown := set(entry.lessons) - known.keys():
            raise CatalogError(f"library {entry.id}: no lesson {sorted(unknown)}")
        for link in [*entry.links]:
            if not link.url.startswith(ALLOWED_LINK_HOSTS):
                raise CatalogError(f"library {entry.id}: {link.url} is not a listed source")
    return file


def load_ai_library(catalog: AiCatalog) -> dict[str, AiEntry]:
    file = _load(catalog.root)
    for entry in file.entries:
        if entry.applies:
            check_changes(f"library {entry.id}", entry.applies.changes, catalog)
    return {entry.id: entry for entry in file.entries}


def credits(catalog: AiCatalog) -> list[Link]:
    return _load(catalog.root).credits


def plan_entry(ir: AiIR, catalog: AiCatalog, entry: AiEntry) -> Plan:
    """The operations that apply an entry, ending with the decision that records it."""
    ops: list[dict[str, Any]] = []
    lines: list[str] = []
    if entry.applies:
        ops, lines, _ = change_ops(ir, catalog, [(entry.title, entry.applies.changes)])
    notes = []
    if not ops:
        notes.append(
            "Nothing in the design changes: "
            + (entry.in_practice or "the design already follows this, or has no such component.")
        )
    topic = f"Principle: {entry.title}"[:200]
    if topic not in {d.topic for d in ir.decisions}:
        ops.append(
            {
                "op": "record_decision",
                "topic": topic,
                "choice": "Adopted",
                "why": entry.problem,
                "alternatives": [f"Not adopting it. Avoid when: {entry.avoid_when}"[:200]],
            }
        )
    return Plan(ops=ops, changes=lines, not_covered=notes)


def learning_path(
    ir: AiIR, catalog: AiCatalog, finding_lessons: dict[str, list[str]]
) -> LearningPath:
    """Lessons behind the design's components, patterns and open findings, in curriculum order.

    finding_lessons maps a finding title to its lesson ids.
    """
    course = curriculum(catalog.root)
    why: dict[str, list[str]] = {}

    def note(lesson_id: str, reason: str) -> None:
        if lesson_id in course["lessons"] and reason not in why.setdefault(lesson_id, []):
            why[lesson_id].append(reason)

    for node in ir.nodes:
        for lesson_id in catalog.kinds[node.kind].lessons:
            note(lesson_id, f"Component: {catalog.kinds[node.kind].title}")
    patterns = load_ai_patterns(catalog.root)
    for decision in ir.decisions:
        for pattern in patterns.values():
            if pattern.title in decision.topic or pattern.title in decision.choice:
                note(pattern.lesson, f"Pattern: {pattern.title}")
    for title, lessons in finding_lessons.items():
        for lesson_id in lessons:
            note(lesson_id, f"Review: {title}")
    return LearningPath(
        source=course["source"],
        lessons=[
            Lesson(
                id=lesson_id,
                phase=course["phases"][lesson_id.split("-")[0]]["title"],
                title=course["lessons"][lesson_id]["title"],
                url=lesson_url(course, lesson_id),
                why=why[lesson_id],
            )
            for lesson_id in sorted(why)
        ],
    )
