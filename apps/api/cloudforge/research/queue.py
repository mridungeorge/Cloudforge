"""The review queue: fetched pages, proposed changes, decisions and model calls, in SQLite.

The worker writes pages and review items. People approve or reject items through the API.
Only ``apply`` changes catalog files, and only for approved items.
"""

import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

Status = Literal["pending", "approved", "rejected", "applied"]

_SCHEMA = """
create table if not exists pages (
  url text not null, fetched_at text not null, status integer not null,
  sha256 text not null, note text not null default '', processed integer not null default 0
);
create index if not exists pages_url on pages (url, fetched_at);
create table if not exists reviews (
  id text primary key, created_at text not null, kind text not null, source_id text not null,
  url text not null, cloud text not null default '', service text not null default '',
  old text not null default '', new text not null default '', quote text not null default '',
  sha256 text not null default '', status text not null default 'pending',
  reviewer text not null default '', decided_at text not null default '',
  applied_at text not null default ''
);
create table if not exists llm_calls (
  at text not null, task text not null, model text not null, prompt_version text not null,
  input_tokens integer not null, output_tokens integer not null, cost_usd text not null
);
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class Review:
    id: str
    created_at: str
    kind: str
    source_id: str
    url: str
    cloud: str
    service: str
    old: str
    new: str
    quote: str
    sha256: str
    status: Status
    reviewer: str
    decided_at: str
    applied_at: str


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class Queue:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def record_page(
        self, url: str, fetched_at: str, status: int, sha256: str, note: str, processed: bool
    ) -> None:
        """``processed`` means the page was fully read, so the same content can be skipped."""
        with self._db() as db:
            db.execute(
                "insert into pages values (?, ?, ?, ?, ?, ?)",
                (url, fetched_at, status, sha256, note, int(processed)),
            )

    def last_hash(self, url: str) -> str:
        """The content hash of the last fully processed fetch of a page, or ''."""
        with self._db() as db:
            row = db.execute(
                "select sha256 from pages where url = ? and processed = 1 "
                "order by fetched_at desc, rowid desc limit 1",
                (url,),
            ).fetchone()
        return str(row["sha256"]) if row else ""

    def propose(
        self,
        *,
        kind: str,
        source_id: str,
        url: str,
        cloud: str = "",
        service: str = "",
        old: str = "",
        new: str = "",
        quote: str = "",
        sha256: str = "",
        once: bool = False,
    ) -> Review | None:
        """Open a review item, unless the same change is already waiting. With ``once``, a
        change that was ever decided is not raised again."""
        with self._db() as db:
            waiting = db.execute(
                "select 1 from reviews where kind = ? and url = ? and service = ? and new = ? "
                "and (status = 'pending' or ?)",
                (kind, url, service, new, int(once)),
            ).fetchone()
            if waiting:
                return None
            review_id = uuid.uuid4().hex
            db.execute(
                "insert into reviews (id, created_at, kind, source_id, url, cloud, service, old, "
                "new, quote, sha256) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (review_id, now(), kind, source_id, url, cloud, service, old, new, quote, sha256),
            )
        return self.get(review_id)

    def get(self, review_id: str) -> Review:
        with self._db() as db:
            row = db.execute("select * from reviews where id = ?", (review_id,)).fetchone()
        if row is None:
            raise NotFound(review_id)
        return Review(**dict(row))

    def list(self, status: Status | None = None) -> list[Review]:
        with self._db() as db:
            if status:
                rows = db.execute(
                    "select * from reviews where status = ? order by created_at", (status,)
                ).fetchall()
            else:
                rows = db.execute("select * from reviews order by created_at").fetchall()
        return [Review(**dict(r)) for r in rows]

    def decide(self, review_id: str, approve: bool, reviewer: str) -> Review:
        with self._db() as db:
            changed = db.execute(
                "update reviews set status = ?, reviewer = ?, decided_at = ? "
                "where id = ? and status = 'pending'",
                ("approved" if approve else "rejected", reviewer, now(), review_id),
            ).rowcount
        if not changed:
            self.get(review_id)  # raises NotFound
            raise Conflict("this item has already been decided")
        return self.get(review_id)

    def mark_applied(self, review_id: str) -> None:
        with self._db() as db:
            db.execute(
                "update reviews set status = 'applied', applied_at = ? where id = ?",
                (now(), review_id),
            )

    def log_call(
        self,
        task: str,
        model: str,
        prompt_version: str,
        input_tokens: int,
        output_tokens: int,
        cost: Decimal,
    ) -> None:
        with self._db() as db:
            db.execute(
                "insert into llm_calls values (?, ?, ?, ?, ?, ?, ?)",
                (now(), task, model, prompt_version, input_tokens, output_tokens, str(cost)),
            )
