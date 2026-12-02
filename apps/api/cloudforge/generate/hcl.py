"""Serialise Python values to HCL. Every user-supplied string passes through here."""

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
# Control characters other than tab, newline and carriage return have no HCL escape.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class Expr(str):
    """An HCL expression written by the generator itself. Never build one from user text."""


def _string(value: str) -> str:
    quoted = json.dumps(_CONTROL.sub("", value), ensure_ascii=False)
    # "${" and "%{" would start template interpolation inside an HCL string.
    return quoted.replace("${", "$${").replace("%{", "%%{")


def _key(key: str) -> str:
    return key if _IDENTIFIER.match(key) else _string(key)


def attributes(
    pairs: Sequence[tuple[str, str]], indent: int, notes: Sequence[str | None] = ()
) -> str:
    """``name = value`` lines, with equals signs aligned the way terraform fmt aligns them.

    A run of single-line attributes shares one width; a multi-line value or a comment ends it.
    """
    pad = "  " * indent
    lines: list[str] = []
    run: list[tuple[str, str]] = []

    def flush() -> None:
        width = max((len(name) for name, _ in run), default=0)
        lines.extend(f"{pad}{name.ljust(width)} = {value}" for name, value in run)
        run.clear()

    for index, (name, value) in enumerate(pairs):
        note = notes[index] if notes else None
        if note or "\n" in value:
            flush()
        if note:
            lines.append(f"{pad}# {note}")
        if "\n" in value:
            lines.append(f"{pad}{name} = {value}")
        else:
            run.append((name, value))
    flush()
    return "\n".join(lines)


def to_hcl(value: Any, indent: int = 0, comments: Mapping[str, str] | None = None) -> str:
    """Format a value. ``comments`` adds a comment line above top-level map keys."""
    pad = "  " * indent
    if isinstance(value, Expr):
        return str(value)
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, Mapping):
        if not value:
            return "{}"
        pairs = [(_key(k), to_hcl(v, indent + 1)) for k, v in value.items()]
        notes = [comments.get(k) if comments else None for k in value]
        return "{\n" + attributes(pairs, indent + 1, notes) + f"\n{pad}}}"
    if isinstance(value, Sequence):
        items = [to_hcl(v, indent + 1) for v in value]
        if not any("\n" in i for i in items) and sum(map(len, items)) < 80:
            return f"[{', '.join(items)}]"
        return "[\n" + "".join(f"{pad}  {i},\n" for i in items) + f"{pad}]"
    raise TypeError(f"cannot write {type(value).__name__} as HCL")
