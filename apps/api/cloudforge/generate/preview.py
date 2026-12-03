"""The generated code for one node, for the inspector (brief section 7).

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
