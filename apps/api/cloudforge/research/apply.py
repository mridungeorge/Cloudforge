"""Write approved SLA changes into packages/catalog/sla/*.yaml. Nothing else edits those files.

Each changed line keeps a comment naming the review item, and the reviewer is kept in the queue.
After applying, bump the catalog version and run make golden, as for any catalog change.
"""

import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import yaml

from cloudforge.research.notes import add_note
from cloudforge.research.queue import Queue, now
from cloudforge.research.sources import sla_file


@dataclass
class Applied:
    review_id: str
    file: Path
    service: str
    old: str
    new: str


class ApplyError(Exception):
    pass


def apply_approved(queue: Queue, catalog_root: Path) -> list[Applied]:
    done: list[Applied] = []
    for review in queue.list("approved"):
        if review.kind == "catalog_note":
            path = add_note(
                catalog_root, cloud=review.cloud, kind=review.service, quote=review.quote,
                url=review.url, reviewer=review.reviewer, review=review.id[:8],
            )  # fmt: skip
            queue.mark_applied(review.id)
            done.append(Applied(review.id, path, review.service, "", "note"))
            continue
        if review.kind != "sla":
            queue.mark_applied(review.id)  # read by a person; nothing to write
            continue
        path = sla_file(catalog_root, review.cloud)
        text = path.read_text(encoding="utf-8")
        line = re.compile(
            rf'^(\s+{re.escape(review.service)}:\s*\{{pct:\s*")([0-9.]+)(".*?)(\s+#.*)?$',
            re.MULTILINE,
        )
        match = line.search(text)
        if match is None:
            raise ApplyError(f"{path.name}: no one-line entry for {review.service}")
        if Decimal(match[2]) != Decimal(review.old):
            raise ApplyError(
                f"{path.name}: {review.service} is {match[2]} now, not {review.old} as when "
                "the item was opened; reject it and let the worker look again"
            )
        note = f"  # {now()[:10]} review {review.id[:8]}"
        updated = text[: match.start()] + match[1] + review.new + match[3] + note
        updated += text[match.end() :]
        parsed = yaml.safe_load(updated)
        if str(parsed["services"][review.service]["pct"]) != review.new:
            raise ApplyError(f"{path.name}: the edit for {review.service} did not take")
        path.write_text(updated, encoding="utf-8", newline="\n")
        queue.mark_applied(review.id)
        done.append(Applied(review.id, path, review.service, review.old, review.new))
    return done
