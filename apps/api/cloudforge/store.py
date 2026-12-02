"""Local project storage in SQLite: immutable IR versions with a movable head.

The Postgres schema in supabase/ is the production target; the switch happens with auth (phase 7).
"""

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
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
"""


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
            return self._state(db, project_id)

    def set_layout(self, project_id: str, version: int, layout: dict[str, Any]) -> None:
        with self._db(write=True) as db:
            changed = db.execute(
                "update versions set layout = ? where project_id = ? and version = ?",
                (json.dumps(layout), project_id, version),
            ).rowcount
            if not changed:
                raise NotFound(f"{project_id} version {version}")
