"""Local project storage in SQLite: immutable IR versions with a movable head.

The Postgres schema in supabase/ is the production target; the switch happens with auth (phase 7).
"""

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from cloudforge.ir.models import ArchitectureIR

SCHEMA = """
create table if not exists projects (
  id text primary key,
  name text not null,
  head integer not null,
  redo text not null default '[]',
  created_at text not null
);
create table if not exists versions (
  project_id text not null references projects (id) on delete cascade,
  version integer not null,
  parent integer,
  document text not null,
  layout text not null default '{}',
  created_at text not null,
  primary key (project_id, version)
);
create trigger if not exists versions_immutable
  before update of project_id, version, parent, document on versions
  begin select raise(abort, 'versions are immutable'); end;
-- Append-only, and deliberately without a foreign key so it outlives a deleted project.
create table if not exists audit_log (
  id integer primary key autoincrement,
  project_id text not null,
  actor text,
  action text not null,
  detail text not null default '{}',
  at text not null
);
create trigger if not exists audit_log_no_update before update on audit_log
  begin select raise(abort, 'audit_log is append-only'); end;
create trigger if not exists audit_log_no_delete before delete on audit_log
  begin select raise(abort, 'audit_log is append-only'); end;
create table if not exists chat_messages (
  id integer primary key autoincrement,
  project_id text not null references projects (id) on delete cascade,
  author text not null check (author in ('user', 'assistant')),
  text text not null,
  trace_id text not null,
  version_before integer,
  version_after integer,
  created_at text not null
);
create table if not exists llm_calls (
  id integer primary key autoincrement,
  project_id text not null references projects (id) on delete cascade,
  trace_id text not null,
  task text not null,
  model text not null,
  prompt_version text not null default '',
  ir_version_before integer,
  ir_version_after integer,
  input_tokens integer not null default 0,
  output_tokens integer not null default 0,
  cache_read_tokens integer not null default 0,
  cache_write_tokens integer not null default 0,
  cost_usd text not null default '0',
  first_token_ms integer,
  total_ms integer,
  stop_reason text,
  tool_calls text not null default '[]',
  used_fallback integer not null default 0,
  created_at text not null
);
"""

_CALL_COLUMNS = frozenset(
    {
        "trace_id",
        "task",
        "model",
        "prompt_version",
        "ir_version_before",
        "ir_version_after",
        "input_tokens",
        "output_tokens",
        "cache_read_tokens",
        "cache_write_tokens",
        "cost_usd",
        "first_token_ms",
        "total_ms",
        "stop_reason",
        "tool_calls",
        "used_fallback",
    }
)


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class ProjectSummary(BaseModel):
    id: str
    name: str
    created_at: str


class VersionInfo(BaseModel):
    version: int
    parent: int | None
    created_at: str


class ProjectState(BaseModel):
    id: str
    name: str
    version: int
    ir: ArchitectureIR
    layout: dict[str, Any]
    can_undo: bool
    can_redo: bool


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _audit(db: sqlite3.Connection, project_id: str, action: str, **detail: Any) -> None:
    """Written in the caller's transaction. The actor stays empty until there is sign-in."""
    db.execute(
        "insert into audit_log (project_id, actor, action, detail, at) values (?, null, ?, ?, ?)",
        (project_id, action, json.dumps(detail), _now()),
    )


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("pragma foreign_keys = on")
            if write:
                # Take the write lock up front so check-then-write cannot race.
                db.execute("begin immediate")
            yield db
            if db.in_transaction:
                db.execute("commit")
        finally:
            db.close()

    def _project(self, db: sqlite3.Connection, project_id: str) -> sqlite3.Row:
        row: sqlite3.Row | None = db.execute(
            "select * from projects where id = ?", (project_id,)
        ).fetchone()
        if row is None:
            raise NotFound(project_id)
        return row

    def _state(self, db: sqlite3.Connection, project_id: str) -> ProjectState:
        project = self._project(db, project_id)
        row = db.execute(
            "select * from versions where project_id = ? and version = ?",
            (project_id, project["head"]),
        ).fetchone()
        return ProjectState(
            id=project_id,
            name=project["name"],
            version=project["head"],
            ir=ArchitectureIR.model_validate_json(row["document"]),
            layout=json.loads(row["layout"]),
            can_undo=row["parent"] is not None,
            can_redo=bool(json.loads(project["redo"])),
        )

    def create(self, name: str, ir: ArchitectureIR) -> ProjectState:
        project_id = uuid.uuid4().hex
        with self._db(write=True) as db:
            db.execute(
                "insert into projects (id, name, head, created_at) values (?, ?, 1, ?)",
                (project_id, name, _now()),
            )
            db.execute(
                "insert into versions (project_id, version, parent, document, created_at) "
                "values (?, 1, null, ?, ?)",
                (project_id, ir.model_dump_json(), _now()),
            )
            _audit(db, project_id, "project.created", version=1)
            return self._state(db, project_id)

    def list_projects(self) -> list[ProjectSummary]:
        with self._db() as db:
            rows = db.execute("select id, name, created_at from projects order by created_at desc")
            return [ProjectSummary(**dict(r)) for r in rows]

    def get(self, project_id: str) -> ProjectState:
        with self._db() as db:
            return self._state(db, project_id)

    def versions(self, project_id: str) -> list[VersionInfo]:
        with self._db() as db:
            self._project(db, project_id)
            rows = db.execute(
                "select version, parent, created_at from versions "
                "where project_id = ? order by version",
                (project_id,),
            )
            return [VersionInfo(**dict(r)) for r in rows]

    def append(self, project_id: str, base_version: int, ir: ArchitectureIR) -> ProjectState:
        with self._db(write=True) as db:
            head = self._project(db, project_id)["head"]
            if head != base_version:
                raise Conflict(f"the design moved on to version {head}")
            (latest,) = db.execute(
                "select max(version) from versions where project_id = ?", (project_id,)
            ).fetchone()
            db.execute(
                "insert into versions (project_id, version, parent, document, layout, created_at) "
                "select ?, ?, ?, ?, layout, ? from versions where project_id = ? and version = ?",
                (project_id, latest + 1, head, ir.model_dump_json(), _now(), project_id, head),
            )
            db.execute(
                "update projects set head = ?, redo = '[]' where id = ?", (latest + 1, project_id)
            )
            _audit(db, project_id, "ir_version.created", version=latest + 1, parent=head)
            return self._state(db, project_id)

    def undo(self, project_id: str) -> ProjectState:
        with self._db(write=True) as db:
            project = self._project(db, project_id)
            (parent,) = db.execute(
                "select parent from versions where project_id = ? and version = ?",
                (project_id, project["head"]),
            ).fetchone()
            if parent is not None:
                redo = [*json.loads(project["redo"]), project["head"]]
                db.execute(
                    "update projects set head = ?, redo = ? where id = ?",
                    (parent, json.dumps(redo), project_id),
                )
                _audit(db, project_id, "ir_version.undone", version=parent)
            return self._state(db, project_id)

    def redo(self, project_id: str) -> ProjectState:
        with self._db(write=True) as db:
            redo = json.loads(self._project(db, project_id)["redo"])
            if redo:
                head = redo.pop()
                db.execute(
                    "update projects set head = ?, redo = ? where id = ?",
                    (head, json.dumps(redo), project_id),
                )
                _audit(db, project_id, "ir_version.redone", version=head)
            return self._state(db, project_id)

    def set_layout(self, project_id: str, version: int, layout: dict[str, Any]) -> None:
        with self._db(write=True) as db:
            changed = db.execute(
                "update versions set layout = ? where project_id = ? and version = ?",
                (json.dumps(layout), project_id, version),
            ).rowcount
            if not changed:
                raise NotFound(f"{project_id} version {version}")

    # -- audit log

    def record(self, project_id: str, action: str, **detail: Any) -> None:
        with self._db(write=True) as db:
            _audit(db, project_id, action, **detail)

    def audit_log(self, project_id: str) -> list[dict[str, Any]]:
        with self._db() as db:
            self._project(db, project_id)
            rows = db.execute(
                "select actor, action, detail, at from audit_log where project_id = ? order by id",
                (project_id,),
            )
            return [dict(r) | {"detail": json.loads(r["detail"])} for r in rows]

    # -- chat history and model call log

    def add_message(
        self,
        project_id: str,
        author: str,
        text: str,
        trace_id: str,
        version_before: int,
        version_after: int,
    ) -> None:
        with self._db(write=True) as db:
            db.execute(
                "insert into chat_messages (project_id, author, text, trace_id, version_before, "
                "version_after, created_at) values (?, ?, ?, ?, ?, ?, ?)",
                (project_id, author, text, trace_id, version_before, version_after, _now()),
            )

    def messages(self, project_id: str) -> list[dict[str, Any]]:
        with self._db() as db:
            self._project(db, project_id)
            rows = db.execute(
                "select author, text, version_before, version_after, created_at "
                "from chat_messages where project_id = ? order by id",
                (project_id,),
            )
            return [dict(r) for r in rows]

    def add_llm_call(self, project_id: str, call: dict[str, Any]) -> None:
        if unknown := set(call) - _CALL_COLUMNS:
            raise ValueError(f"unknown llm_calls columns: {sorted(unknown)}")
        row = call | {"project_id": project_id, "created_at": _now()}
        if "tool_calls" in row:
            row["tool_calls"] = json.dumps(row["tool_calls"])
        columns = ", ".join(row)
        marks = ", ".join("?" * len(row))
        with self._db(write=True) as db:
            db.execute(f"insert into llm_calls ({columns}) values ({marks})", tuple(row.values()))

    def llm_calls(self, project_id: str) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(
                "select * from llm_calls where project_id = ? order by id", (project_id,)
            )
            return [dict(r) for r in rows]

    def month_spend(self, project_id: str) -> Decimal:
        """Model cost this calendar month (UTC)."""
        with self._db() as db:
            rows = db.execute(
                "select cost_usd from llm_calls where project_id = ? and created_at >= ?",
                (project_id, _now()[:7]),
            )
            return sum((Decimal(r["cost_usd"]) for r in rows), Decimal(0))
