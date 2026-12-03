"""blueprint_section: a short plain-language introduction per blueprint section, in parallel.

The sections themselves are built by code from the engines. The model only writes the lead-in,
and a lead-in that quotes a figure the section does not contain is thrown away.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from cloudforge.agent.guard import NumberGuard
from cloudforge.assist import data, system
from cloudforge.blueprint.document import Section
from cloudforge.llm.client import LLMClient, LLMError, Turn
from cloudforge.llm.config import TaskName

TASK: TaskName = "blueprint_section"


@dataclass
class Narration:
    prose: dict[str, str] = field(default_factory=dict)
    rejected: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    turns: list[Turn] = field(default_factory=list)
    prompt_version: str = ""


def _content(section: Section) -> str:
    parts: list[str] = []
    for kind, value in section.blocks:
        if kind == "p":
            parts.append(str(value))
        elif kind == "ul":
            parts += [f"- {v}" for v in value]
        elif kind == "table":
            head, rows = value
            parts += [" | ".join(head), *(" | ".join(r) for r in rows)]
        elif kind == "diagram":
            parts.append(f"(diagram: {value.title})")
    return "\n".join(parts)


def narrate(llm: LLMClient, sections: list[Section]) -> Narration:
    blocks, version = system(TASK)
    out = Narration(prompt_version=version)
    workers = llm.config.tasks[TASK].concurrency or 1

    def one(section: Section) -> tuple[Section, str, Turn | None, str]:
        content = _content(section)
        message = data("section", content, title=json.dumps(section.title)[1:-1])
        try:
            prose, turn = llm.text(
                TASK, system=blocks, messages=[{"role": "user", "content": message}]
            )
        except LLMError:
            return section, "", None, content
        return section, prose.strip(), turn, content

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results: list[tuple[Section, str, Any, str]] = list(pool.map(one, sections))
    for section, prose, turn, content in results:
        if turn is None:
            out.failed.append(section.title)
            continue
        out.turns.append(turn)
        guard = NumberGuard()
        guard.allow(content)
        if not prose or guard.unsupported(prose):
            out.rejected.append(section.title)
            continue
        out.prose[section.title] = prose
    return out
