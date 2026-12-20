"""Input and output checks, driven by the rule files in guardrails/.

These are pattern rules: a first line of defence that is cheap to run and easy to read. They do
not make the system safe by themselves. Add a classifier where the review says the risk is high.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class Checked:
    text: str
    blocked: str | None = None
    notes: list[str] = field(default_factory=list)


def load(root: Path, node_id: str) -> dict[str, Any]:
    rules: dict[str, Any] = yaml.safe_load(
        (root / "guardrails" / f"{node_id}.yaml").read_text("utf-8")
    )
    return rules


def _redact(text: str, patterns: dict[str, str], notes: list[str]) -> str:
    for label, pattern in patterns.items():
        text, count = re.subn(pattern, f"[{label}]", text)
        if count:
            notes.append(f"redacted {count} {label}")
    return text


def check_input(rules: dict[str, Any], text: str) -> Checked:
    result = Checked(text)
    if rules["injection_check"]:
        for pattern in rules["injection_patterns"]:
            if re.search(pattern, text, re.IGNORECASE):
                result.blocked = "the message looks like an attempt to override instructions"
                return result
    if rules["topic_filter"]:
        for topic in rules["blocked_topics"]:
            if topic.lower() in text.lower():
                result.blocked = f"this assistant does not cover {topic}"
                return result
    if rules["pii_redaction"]:
        result.text = _redact(text, rules["pii_patterns"], result.notes)
    return result


def check_output(rules: dict[str, Any], text: str, sources: list[str], retrieved: bool) -> Checked:
    result = Checked(text)
    if rules["policy_check"]:
        for phrase in rules["blocked_phrases"]:
            if phrase.lower() in text.lower():
                result.blocked = "the reply broke an output rule"
                return result
    if rules["grounding_check"] and retrieved and not sources:
        result.notes.append("ungrounded: no passage supports this reply")
    if rules["pii_check"]:
        result.text = _redact(text, rules["pii_patterns"], result.notes)
    return result
