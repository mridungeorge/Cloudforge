"""The generated code for one node, for the inspector (brief section 7), and the nodes behind a
failed validation step (brief section 12).

Every generated value carries an `# ir node: ID` or `# ir edge: FROM -> TO` comment. A preview is
those commented entries, cut from the generators' own output; nothing is written for it.
"""

import re
from dataclasses import dataclass

_OPENERS = ("{", "[", "(", "<<EOT", "<<-EOT")


@dataclass(frozen=True)
class Snippet:
    file: str
    context: str  # the map or block the entry sits in
    text: str


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _context(lines: list[str], at: int, indent: int) -> str:
    for line in reversed(lines[:at]):
        stripped = line.strip()
        if stripped and _indent(line) < indent and stripped.endswith("{"):
            head = stripped.removesuffix("{").strip().removesuffix("=").strip()
            return head.strip('"') or "locals"
    return ""


def _entry(lines: list[str], start: int, indent: int) -> list[str]:
    """The entry after a comment: one line, or up to the bracket that closes it."""
    taken: list[str] = []
    for line in lines[start:]:
        if line.strip().startswith("#") and _indent(line) == indent:
            if taken:
                break
            continue
        taken.append(line)
        if len(taken) == 1 and not line.rstrip().endswith(_OPENERS):
            break
        if len(taken) > 1 and _indent(line) == indent and line.strip()[:1] in ("}", "]", ")"):
            break
    return taken


def snippets(files: dict[str, str], node_id: str) -> list[Snippet]:
    mark = re.compile(
        rf"#\s*ir (?:node: {re.escape(node_id)}(?:\s|$|\()|edge: .*\b{re.escape(node_id)}\b)"
    )
    found = []
    for name, text in sorted(files.items()):
        if not name.endswith((".tf", ".yml", ".yaml")):
            continue
        lines = text.splitlines()
        for at, line in enumerate(lines):
            if not mark.search(line):
                continue
            if "ir edge:" in line:
                ends = line.split("ir edge:", 1)[1].split("->")
                if node_id not in (e.strip() for e in ends):
                    continue
            indent = _indent(line)
            body = _entry(lines, at + 1, indent)
            block = [line, *body]
            text_out = "\n".join(b[indent:] if _indent(b) >= indent else b.strip() for b in block)
            found.append(Snippet(name, _context(lines, at, indent), text_out.rstrip()))
    return found


_ID = r"([a-z][a-z0-9_-]*)"
_TRACE = re.compile(rf"#\s*ir (?:node: {_ID}|edge: {_ID} -> {_ID})")
_KEY = re.compile(r'\["([a-z][a-z0-9_-]*)"\]')
_AT = re.compile(r"([\w./-]+\.tf)(?: line |:)(\d+)")


def _node_above(lines: list[str], number: int) -> list[str]:
    """The node or edge named by the nearest trace comment at or above a line."""
    for line in reversed(lines[: max(number, 0)]):
        if match := _TRACE.search(line):
            return [m for m in match.groups() if m]
        if line.strip() in ("locals {", "}") and not line.startswith(" "):
            return []
    return []


def failed_nodes(output: str, files: dict[str, str], node_ids: set[str]) -> list[str]:
    """Node ids a tool's failure output points at: map keys, trace comments, or a line of a
    generated file whose entry carries a trace comment."""
    found: set[str] = set()
    for match in _TRACE.finditer(output):
        found.update(m for m in match.groups() if m)
    found.update(_KEY.findall(output))
    for path, number in _AT.findall(output):
        name = next((n for n in sorted(files) if n.endswith("/" + path) or n == path), None)
        if name:
            found.update(_node_above(files[name].splitlines(), int(number)))
    return sorted(found & node_ids)
