"""The blueprint as a PDF (FR-15), written directly: no browser and no PDF library.

The file is PDF 1.4 using the standard Helvetica fonts, uncompressed, and plain ASCII, so it
travels in the bundle like every other text file and is byte-for-byte repeatable. Diagrams are
drawn from the same Archify documents the HTML pages are rendered from, with a fixed layout per
type: architecture in columns by distance from the entry point, sequence as lifelines, and data
flow by stage and row.
"""

from collections import deque
from typing import Any

from cloudforge.blueprint.archify import Diagram
from cloudforge.blueprint.document import Section

WIDTH, HEIGHT = 595.0, 842.0  # A4 in points
MARGIN = 48.0
TEXT_WIDTH = WIDTH - 2 * MARGIN

# Helvetica advance widths (1/1000 em) for ASCII 32 to 126, from the standard font metrics.
_WIDTHS = [
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
]  # fmt: skip
_PLAIN = {
    "→": "->", "←": "<-", "↔": "<->", "–": "-", "—": "-", "‘": "'", "’": "'", "“": '"',
    "”": '"', "…": "...", "≥": ">=", "≤": "<=", "×": "x", "•": "-", "·": "-", " ": " ",
    "✓": "yes", "✗": "no", "≈": "~",
}  # fmt: skip


def _clean(text: str) -> str:
    out = []
    for char in str(text):
        char = _PLAIN.get(char, char)
        out.append(char if all(32 <= ord(c) < 256 for c in char) else "?")
    return "".join(out)


def width(text: str, size: float, bold: bool = False) -> float:
    total = sum(_WIDTHS[ord(c) - 32] if 32 <= ord(c) < 127 else 556 for c in text)
    return total * size / 1000 * (1.06 if bold else 1.0)


def _literal(text: str) -> str:
    """A PDF string: brackets and backslashes escaped, Latin-1 beyond ASCII as octal."""
    out = []
    for char in text:
        code = ord(char)
        if char in "()\\":
            out.append("\\" + char)
        elif 32 <= code < 127:
            out.append(char)
        else:
            out.append(f"\\{code:03o}")
    return "(" + "".join(out) + ")"


def _fit(word: str, size: float, room: float, bold: bool) -> int:
    """How many leading characters of ``word`` fit in ``room``, in one pass over them."""
    total = 0
    for i, c in enumerate(word):
        total += _WIDTHS[ord(c) - 32] if 32 <= ord(c) < 127 else 556
        if total * size / 1000 * (1.06 if bold else 1.0) > room:
            return i
    return len(word)


def wrap(text: str, size: float, room: float, bold: bool = False) -> list[str]:
    lines: list[str] = []
    line = ""
    for word in _clean(text).split():
        while (fits := _fit(word, size, room, bold)) < len(word):  # a long word is cut
            cut = max(fits, 1)
            if line:
                lines.append(line)
                line = ""
            lines.append(word[:cut])
            word = word[cut:]
        candidate = f"{line} {word}" if line else word
        if width(candidate, size, bold) <= room:
            line = candidate
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines or [""]


def _n(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


class _Pages:
    """Draws in top-left coordinates and keeps one content stream per page."""

    def __init__(self) -> None:
        self.pages: list[list[str]] = []
        self.sizes: list[tuple[float, float]] = []
        self.y = MARGIN
        self.new()

    def new(self, landscape: bool = False) -> None:
        self.pages.append([])
        self.sizes.append((HEIGHT, WIDTH) if landscape else (WIDTH, HEIGHT))
        self.y = MARGIN

    @property
    def h(self) -> float:
        return self.sizes[-1][1]

    @property
    def tw(self) -> float:
        """Text width on the current page."""
        return self.sizes[-1][0] - 2 * MARGIN

    @property
    def ops(self) -> list[str]:
        return self.pages[-1]

    def room(self, needed: float) -> None:
        if self.y + needed > self.h - MARGIN:
            self.new()

    def text(self, x: float, y: float, text: str, size: float = 10, bold: bool = False) -> None:
        font = "F2" if bold else "F1"
        base = self.h - y - size
        self.ops.append(
            f"BT /{font} {_n(size)} Tf {_n(x)} {_n(base)} Td {_literal(_clean(text))} Tj ET"
        )

    def line(self, x1: float, y1: float, x2: float, y2: float, grey: float = 0.0) -> None:
        self.ops.append(
            f"{_n(grey)} G {_n(x1)} {_n(self.h - y1)} m {_n(x2)} {_n(self.h - y2)} l S 0 G"
        )

    def box(
        self, x: float, y: float, w: float, h: float, grey: float = 0.0, dash: bool = False
    ) -> None:
        pattern = "[3 2] 0 d " if dash else ""
        reset = " [] 0 d" if dash else ""
        self.ops.append(
            f"{pattern}{_n(grey)} G {_n(x)} {_n(self.h - y - h)} {_n(w)} {_n(h)} re S 0 G{reset}"
        )

    def arrow(self, x1: float, y1: float, x2: float, y2: float) -> None:
        self.line(x1, y1, x2, y2)
        length = max(((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5, 0.01)
        ux, uy = (x2 - x1) / length, (y2 - y1) / length
        left = (x2 - 6 * ux - 3 * uy, y2 - 6 * uy + 3 * ux)
        right = (x2 - 6 * ux + 3 * uy, y2 - 6 * uy - 3 * ux)
        self.ops.append(
            f"{_n(x2)} {_n(self.h - y2)} m {_n(left[0])} {_n(self.h - left[1])} l "
            f"{_n(right[0])} {_n(self.h - right[1])} l h f"
        )

    def label(self, x: float, y: float, text: str, size: float = 5.5) -> None:
        """A small label centred on (x, y), on white so lines behind it do not cross the text."""
        text = _clean(text)
        w = width(text, size) + 3
        self.ops.append(
            f"1 g {_n(x - w / 2)} {_n(self.h - y - size / 2 - 1.5)} {_n(w)} {_n(size + 3)} re f 0 g"
        )
        self.text(x - w / 2 + 1.5, y - size / 2, text, size)

    def connect(
        self, a: tuple[float, float], b: tuple[float, float], w: float, h: float, text: str = ""
    ) -> None:
        """An arrow between two boxes of the same size, from the facing sides."""
        (x1, y1), (x2, y2) = a, b
        if x2 >= x1 + w:
            start, end = (x1 + w, y1 + h / 2), (x2, y2 + h / 2)
        elif x2 + w <= x1:
            start, end = (x1, y1 + h / 2), (x2 + w, y2 + h / 2)
        elif y2 > y1:
            start, end = (x1 + w / 2, y1 + h), (x2 + w / 2, y2)
        else:
            start, end = (x1 + w / 2, y1), (x2 + w / 2, y2 + h)
        self.arrow(*start, *end)
        if text:
            mid_x, mid_y = (start[0] + end[0]) / 2, (start[1] + end[1]) / 2
            if abs(end[0] - start[0]) >= abs(end[1] - start[1]):
                self.label(mid_x, mid_y - 6, text)
            else:
                self.label(mid_x + width(_clean(text), 5.5) / 2 + 5, mid_y, text)

    def fit(
        self, x: float, y: float, text: str, room: float, size: float, bold: bool = False
    ) -> None:
        """One line of text, shortened to fit the room."""
        text = _clean(text)
        while text and width(text, size, bold) > room:
            text = text[:-2] + "." if len(text) > 2 else ""
        self.text(x, y, text, size, bold)


def _paragraph(out: _Pages, text: str, size: float = 10, indent: float = 0) -> None:
    for line in wrap(text, size, TEXT_WIDTH - indent):
        out.room(size * 1.4)
        out.text(MARGIN + indent, out.y, line, size)
        out.y += size * 1.4
    out.y += size * 0.5


def _table(out: _Pages, head: list[str], rows: list[list[str]]) -> None:
    size, pad = 8.0, 3.0
    columns = len(head)
    wanted = [
        max(
            [width(_clean(h), size, True)]
            + [width(_clean(r[i]) if i < len(r) else "", size) for r in rows]
        )
        for i, h in enumerate(head)
    ]
    floor = TEXT_WIDTH / columns / 2
    total = sum(min(max(w, floor), TEXT_WIDTH) for w in wanted) or 1
    widths = [min(max(w, floor), TEXT_WIDTH) * TEXT_WIDTH / total for w in wanted]

    def row(cells: list[str], bold: bool) -> None:
        wrapped = [
            wrap(cells[i] if i < len(cells) else "", size, widths[i] - 2 * pad, bold)
            for i in range(columns)
        ]
        height = max(len(w) for w in wrapped) * size * 1.3 + 2 * pad
        if height > HEIGHT - 2 * MARGIN:  # a cell taller than a page is cut
            keep = int((HEIGHT - 2 * MARGIN - 2 * pad) / (size * 1.3)) - 1
            wrapped = [w[:keep] + (["..."] if len(w) > keep else []) for w in wrapped]
            height = (keep + 1) * size * 1.3 + 2 * pad
        out.room(height)
        x = MARGIN
        for i, lines in enumerate(wrapped):
            out.box(x, out.y, widths[i], height, grey=0.6)
            for n, line in enumerate(lines):
                out.text(x + pad, out.y + pad + n * size * 1.3, line, size, bold)
            x += widths[i]
        out.y += height

    row(head, True)
    for cells in rows:
        row([str(c) for c in cells], False)
    out.y += 8


def _depths(components: list[dict[str, Any]], connections: list[dict[str, Any]]) -> dict[str, int]:
    ids = [c["id"] for c in components]
    incoming = {c["to"] for c in connections}
    # Requests start outside: from the external components, else from anything with no input.
    starts = [c["id"] for c in components if c.get("type") == "external"]
    starts = starts or [i for i in ids if i not in incoming] or ids[:1]
    depth = {i: 0 for i in starts}
    queue = deque(starts)
    while queue:
        node = queue.popleft()
        for c in connections:
            if c["from"] == node and c["to"] not in depth:
                depth[c["to"]] = depth[node] + 1
                queue.append(c["to"])
    last = max(depth.values(), default=0)
    for i in ids:  # not on any path: a column of their own at the end
        depth.setdefault(i, last + 1)
    return depth


def _architecture(out: _Pages, doc: dict[str, Any], top: float) -> None:
    components = doc.get("components", [])
    connections = [c for c in doc.get("connections", []) if c["from"] != c["to"]]
    depth = _depths(components, connections)
    columns = max(depth.values(), default=0) + 1
    by_column: dict[int, list[str]] = {}
    for c in components:
        by_column.setdefault(depth[c["id"]], []).append(c["id"])
    tallest = max(len(v) for v in by_column.values()) if by_column else 1
    room_h = out.h - MARGIN - top - 30
    gap = 40.0
    box_w = min(120.0, (out.tw - gap * (columns - 1)) / columns)
    box_h = min(36.0, room_h / tallest - 10)
    pos: dict[str, tuple[float, float]] = {}
    for column, members in by_column.items():
        for row, cid in enumerate(members):
            pos[cid] = (MARGIN + column * (box_w + gap), top + 24 + row * (box_h + 10))
    labels = {c["id"]: c for c in components}
    # Columns follow the request path, not the network, so nested groups would overlap: the
    # widest group is drawn around everything and the others are listed under the diagram.
    groups = sorted(doc.get("boundaries", []), key=lambda b: -len(b.get("wraps", [])))
    bottom = max((y for _, y in pos.values()), default=top) + box_h
    if groups and pos:
        out.box(MARGIN - 8, top + 10, out.tw + 16, bottom - top + 4, grey=0.55, dash=True)
        out.fit(MARGIN - 6, top + 12, groups[0].get("label", ""), out.tw, 6)
    for cid, (x, y) in pos.items():
        out.box(x, y, box_w, box_h)
        out.fit(x + 3, y + 4, labels[cid].get("label", cid), box_w - 6, 7, bold=True)
        out.fit(x + 3, y + 15, labels[cid].get("sublabel", ""), box_w - 6, 6)
    for c in connections:
        if c["from"] in pos and c["to"] in pos:
            out.connect(pos[c["from"]], pos[c["to"]], box_w, box_h, c.get("label", ""))
    y = bottom + 24
    for group in groups[1:]:
        names = [labels[w].get("label", w) for w in group.get("wraps", []) if w in labels]
        for line in wrap(f"{group.get('label', '')}: {', '.join(names)}", 7, out.tw):
            out.text(MARGIN, y, line, 7)
            y += 10


def _sequence(out: _Pages, doc: dict[str, Any], top: float) -> None:
    people = doc.get("participants", [])
    messages = doc.get("messages", [])
    if not people:
        return
    step = out.tw / len(people)
    x = {p["id"]: MARGIN + step * (i + 0.5) for i, p in enumerate(people)}
    spacing = min(22.0, (out.h - MARGIN - top - 50) / max(len(messages), 1))
    bottom = top + 34 + spacing * (len(messages) + 1)
    for p in people:
        out.box(x[p["id"]] - step / 2 + 2, top + 10, step - 4, 18)
        out.fit(x[p["id"]] - step / 2 + 4, top + 15, p.get("label", p["id"]), step - 8, 6.5, True)
        out.line(x[p["id"]], top + 28, x[p["id"]], bottom, grey=0.6)
    for n, m in enumerate(messages, 1):
        if m["from"] not in x or m["to"] not in x:
            continue
        y = top + 34 + n * spacing
        out.arrow(x[m["from"]], y, x[m["to"]], y)
        left = min(x[m["from"]], x[m["to"]])
        span = max(abs(x[m["to"]] - x[m["from"]]), step) - 4
        out.fit(left + 2, y - 8, f"{n}. {m.get('label', '')}", span, 5.5)


def _dataflow(out: _Pages, doc: dict[str, Any], top: float) -> None:
    stages = doc.get("stages", [])
    nodes = doc.get("nodes", [])
    if not stages:
        return
    column = out.tw / len(stages)
    box_w, box_h = column - 60, 30.0
    for i, stage in enumerate(stages):
        out.fit(MARGIN + i * column + 4, top + 10, stage.get("label", ""), column - 8, 7, True)
    pos = {
        n["id"]: (
            MARGIN + n.get("stage", 0) * column + 8,
            top + 30 + n.get("row", 0) * (box_h + 22),
        )
        for n in nodes
    }
    for n in nodes:
        x, y = pos[n["id"]]
        out.box(x, y, box_w, box_h)
        out.fit(x + 3, y + 4, n.get("label", n["id"]), box_w - 6, 7, True)
        out.fit(x + 3, y + 15, n.get("sublabel", ""), box_w - 6, 6)
    for f in doc.get("flows", []):
        if f["from"] not in pos or f["to"] not in pos:
            continue
        label = " ".join(v for v in (f.get("label"), f.get("classification")) if v)
        out.connect(pos[f["from"]], pos[f["to"]], box_w, box_h, label)


def _diagram(out: _Pages, item: Diagram) -> None:
    out.new(landscape=True)  # each diagram gets a landscape page
    out.text(MARGIN, out.y, item.title, 11, bold=True)
    top = out.y + 14
    draw = {"architecture": _architecture, "sequence": _sequence, "dataflow": _dataflow}
    if item.mode in draw:
        draw[item.mode](out, item.document, top)
    out.new()


def _objects(pages: list[list[str]], sizes: list[tuple[float, float]]) -> list[str]:
    streams = ["\n".join(ops) for ops in pages]
    count = len(streams)
    kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(count))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {count} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]
    for i, stream in enumerate(streams):
        page_w, page_h = sizes[i]
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_n(page_w)} {_n(page_h)}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {6 + 2 * i} 0 R >>"
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    return objects


def render(title: str, sections: list[Section], stamp: str) -> str:
    out = _Pages()
    for line in wrap(title, 18, TEXT_WIDTH, bold=True):
        out.text(MARGIN, out.y, line, 18, bold=True)
        out.y += 24
    _paragraph(out, stamp, 9)
    for section in sections:
        out.room(60)
        out.y += 8
        out.text(MARGIN, out.y, section.title, 13, bold=True)
        out.y += 16
        out.line(MARGIN, out.y, WIDTH - MARGIN, out.y, grey=0.7)
        out.y += 6
        for kind, value in section.blocks:
            if kind == "p":
                _paragraph(out, value)
            elif kind == "ul":
                for item in value:
                    out.room(14)
                    out.text(MARGIN, out.y, "-", 10)
                    _paragraph(out, item, indent=12)
            elif kind == "table":
                _table(out, *value)
            elif kind == "diagram":
                _diagram(out, value)
    kept = [(ops, size) for ops, size in zip(out.pages, out.sizes, strict=True) if ops]
    pages = [ops for ops, _ in kept]
    sizes = [size for _, size in kept]
    for number, ops in enumerate(pages, 1):
        footer = f"{_clean(title)} - page {number} of {len(pages)}"
        ops.append(f"BT /F1 7 Tf {_n(MARGIN)} {_n(MARGIN / 2)} Td {_literal(footer)} Tj ET")
    body = "%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(_objects(pages, sizes), 1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{obj}\nendobj\n"
    start = len(body)
    body += f"xref\n0 {len(offsets) + 1}\n0000000000 65535 f \n"
    body += "".join(f"{o:010d} 00000 n \n" for o in offsets)
    body += f"trailer\n<< /Size {len(offsets) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n"
    return body
