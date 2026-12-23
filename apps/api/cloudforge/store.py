"""Project storage in SQLite: immutable IR versions with a movable head.

Used when neither Supabase (supabase.py) nor a Postgres database (postgres.py) is configured.
"""

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from cloudforge.ai.models import AiIR
from cloudforge.ir.models import ArchitectureIR

SCHEMA = """
create table if not exists projects (
  id text primary key,
  name text not null,
  head integer not null,
  redo text not null default '[]',
  created_at text not null
);
create table if not exists users (
  id text primary key,
  email text not null unique,
  password_hash text not null,
  created_at text not null
);
create table if not exists sessions (
  token_hash text primary key,
  user_id text not null references users (id) on delete cascade,
  expires_at text not null
);
create table if not exists password_resets (
  token_hash text primary key,
  user_id text not null references users (id) on delete cascade,
  expires_at text not null
);
create table if not exists mfa_factors (
  user_id text primary key references users (id) on delete cascade,
  secret text not null,
  verified integer not null default 0,
  last_step integer not null default 0
);
create table if not exists project_members (
  project_id text not null references projects (id) on delete cascade,
  user_id text not null references users (id) on delete cascade,
  role text not null check (role in ('owner', 'editor', 'viewer')),
  primary key (project_id, user_id)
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
-- Append-only, and deliberately without a foreign key so it outlives a deleted project. The actor
-- is a user id, so a deleted account's email does not stay behind (X-ffab5de08f).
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
create table if not exists lab_evidence (
  id integer primary key autoincrement,
  project_id text not null references projects (id) on delete cascade,
  version integer not null,
  results text not null,
  created_at text not null
);
create table if not exists comments (
  id integer primary key autoincrement,
  project_id text not null references projects (id) on delete cascade,
  node_id text,
  author text references users (id) on delete set null,
  text text not null,
  resolved integer not null default 0,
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
  user_id text,
  retry_count integer not null default 0,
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
        "retry_count",
    }
)
# Columns added after the first release, for databases made before them.
_ADDED = {
    "llm_calls": {"user_id": "text", "retry_count": "integer not null default 0"},
    # aal2 once the session has passed the second factor, as Supabase names it.
    "sessions": {"aal": "text not null default 'aal1'"},
}


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class ProjectSummary(BaseModel):
    id: str
    name: str
    created_at: str
    domain: str = "cloud"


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


class AiProjectState(BaseModel):
    """A project whose design is an AI system (docs/BUILD_PROMPT_AI.md)."""

    id: str
    name: str
    version: int
    ir: AiIR
    layout: dict[str, Any]
    can_undo: bool
    can_redo: bool


State = TypeVar("State", ProjectState, AiProjectState)
_DOMAIN: dict[type[BaseModel], str] = {ProjectState: "cloud", AiProjectState: "ai"}


def in_domain(project_id: str, document: dict[str, Any], kind: type[BaseModel]) -> None:
    """A project is a cloud design or an AI design for good; the other's routes do not see it."""
    if document.get("domain", "cloud") != _DOMAIN[kind]:
        raise NotFound(f"{project_id} is not a {_DOMAIN[kind]} design")


def _now() -> str:
    return datetime.now(UTC).isoformat()


# Who is acting (their user id), set for the current request by sign-in.
actor: ContextVar[str | None] = ContextVar("actor", default=None)


def _audit(db: sqlite3.Connection, project_id: str, action: str, **detail: Any) -> None:
    """Written in the caller's transaction."""
    db.execute(
        "insert into audit_log (project_id, actor, action, detail, at) values (?, ?, ?, ?, ?)",
        (project_id, actor.get(), action, json.dumps(detail), _now()),
    )


MAX_VERSION = 2**31 - 1


def _check_version(project_id: str, version: int) -> None:
    """A version number no design can reach is simply not found: the database's integer
    column would otherwise fail on it with an error the caller sees as a 500."""
    if not 1 <= version <= MAX_VERSION:
        raise NotFound(f"{project_id} version {version}")


class Store:
    # postgres.py reuses every query here and replaces only this, __init__ and _db.
    domain_sql = "json_extract(v.document, '$.domain')"

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(SCHEMA)
            for table, columns in _ADDED.items():
                have = {r["name"] for r in db.execute(f"pragma table_info({table})")}
                for name, kind in columns.items():
                    if name not in have:
                        db.execute(f"alter table {table} add column {name} {kind}")

    def ping(self) -> None:
        """Raises if the database cannot answer; the health check calls it."""
        with self._db() as db:
            db.execute("select 1").fetchone()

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

    def _state(self, db: sqlite3.Connection, project_id: str, kind: type[State]) -> State:
        project = self._project(db, project_id)
        row = db.execute(
            "select * from versions where project_id = ? and version = ?",
            (project_id, project["head"]),
        ).fetchone()
        document = json.loads(row["document"])
        in_domain(project_id, document, kind)
        return kind.model_validate(
            {
                "id": project_id,
                "name": project["name"],
                "version": project["head"],
                "ir": document,
                "layout": json.loads(row["layout"]),
                "can_undo": row["parent"] is not None,
                "can_redo": bool(json.loads(project["redo"])),
            }
        )

    def create(self, name: str, ir: ArchitectureIR, owner: str | None = None) -> ProjectState:
        return self._create(name, ir, owner, ProjectState)

    def ai_create(self, name: str, ir: AiIR, owner: str | None = None) -> AiProjectState:
        return self._create(name, ir, owner, AiProjectState)

    def _create(self, name: str, ir: BaseModel, owner: str | None, kind: type[State]) -> State:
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
            if owner:
                db.execute(
                    "insert into project_members values (?, ?, 'owner')", (project_id, owner)
                )
            _audit(db, project_id, "project.created", version=1)
            return self._state(db, project_id, kind)

    def list_projects(self, user_id: str) -> list[ProjectSummary]:
        with self._db() as db:
            rows = db.execute(
                "select p.id, p.name, p.created_at, "
                f"coalesce({self.domain_sql}, 'cloud') as domain "
                "from projects p join project_members m on m.project_id = p.id "
                "join versions v on v.project_id = p.id and v.version = 1 "
                "where m.user_id = ? order by p.created_at desc",
                (user_id,),
            )
            return [ProjectSummary(**dict(r)) for r in rows]

    def get(self, project_id: str) -> ProjectState:
        with self._db() as db:
            return self._state(db, project_id, ProjectState)

    def ai_get(self, project_id: str) -> AiProjectState:
        with self._db() as db:
            return self._state(db, project_id, AiProjectState)

    def versions(self, project_id: str) -> list[VersionInfo]:
        with self._db() as db:
            self._project(db, project_id)
            rows = db.execute(
                "select version, parent, created_at from versions "
                "where project_id = ? order by version",
                (project_id,),
            )
            return [VersionInfo(**dict(r)) for r in rows]

    def version_ir(self, project_id: str, version: int) -> ArchitectureIR:
        """The design as it was saved at one version."""
        return ArchitectureIR.model_validate_json(self._document(project_id, version))

    def ai_version_ir(self, project_id: str, version: int) -> AiIR:
        return AiIR.model_validate_json(self._document(project_id, version))

    def _document(self, project_id: str, version: int) -> str:
        _check_version(project_id, version)
        with self._db() as db:
            self._project(db, project_id)
            row = db.execute(
                "select document from versions where project_id = ? and version = ?",
                (project_id, version),
            ).fetchone()
            if row is None:
                raise NotFound(f"{project_id} version {version}")
            document: str = row["document"]
            return document

    def append(self, project_id: str, base_version: int, ir: ArchitectureIR) -> ProjectState:
        return self._append(project_id, base_version, ir, ProjectState)

    def ai_append(self, project_id: str, base_version: int, ir: AiIR) -> AiProjectState:
        return self._append(project_id, base_version, ir, AiProjectState)

    def _append(
        self, project_id: str, base_version: int, ir: BaseModel, kind: type[State]
    ) -> State:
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
            return self._state(db, project_id, kind)

    def undo(self, project_id: str) -> ProjectState:
        return self._undo(project_id, ProjectState)

    def ai_undo(self, project_id: str) -> AiProjectState:
        return self._undo(project_id, AiProjectState)

    def ai_redo(self, project_id: str) -> AiProjectState:
        return self._redo(project_id, AiProjectState)

    def _undo(self, project_id: str, kind: type[State]) -> State:
        with self._db(write=True) as db:
            self._state(db, project_id, kind)  # the other domain's routes cannot move it
            project: sqlite3.Row = self._project(db, project_id)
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
            return self._state(db, project_id, kind)

    def redo(self, project_id: str) -> ProjectState:
        return self._redo(project_id, ProjectState)

    def _redo(self, project_id: str, kind: type[State]) -> State:
        with self._db(write=True) as db:
            self._state(db, project_id, kind)
            redo = json.loads(self._project(db, project_id)["redo"])
            if redo:
                head = redo.pop()
                db.execute(
                    "update projects set head = ?, redo = ? where id = ?",
                    (head, json.dumps(redo), project_id),
                )
                _audit(db, project_id, "ir_version.redone", version=head)
            return self._state(db, project_id, kind)

    def set_layout(self, project_id: str, version: int, layout: dict[str, Any]) -> None:
        _check_version(project_id, version)
        with self._db(write=True) as db:
            changed = db.execute(
                "update versions set layout = ? where project_id = ? and version = ?",
                (json.dumps(layout), project_id, version),
            ).rowcount
            if not changed:
                raise NotFound(f"{project_id} version {version}")

    # -- accounts, sessions and members

    def add_user(self, email: str, password_hash: str) -> str:
        user_id = uuid.uuid4().hex
        with self._db(write=True) as db:
            if db.execute("select 1 from users where email = ?", (email,)).fetchone():
                raise Conflict("there is already an account with that email")
            first = db.execute("select 1 from users limit 1").fetchone() is None
            db.execute(
                "insert into users values (?, ?, ?, ?)", (user_id, email, password_hash, _now())
            )
            if first:  # projects made before sign-in existed would otherwise be unreachable
                db.execute(
                    "insert into project_members select id, ?, 'owner' from projects", (user_id,)
                )
        return user_id

    def user_by_email(self, email: str) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute("select * from users where email = ?", (email,)).fetchone()
            return dict(row) if row else None

    def add_session(
        self,
        token_hash: str,
        user_id: str,
        expires_at: str,
        aal: str = "aal1",
        password_hash: str | None = None,
    ) -> bool:
        """Start a session. Given the hash a sign-in checked, only while it is still the
        account's: a reset in between ends sessions and must not miss this one (X-56eddedf7c)."""
        with self._db(write=True) as db:
            db.execute("delete from sessions where expires_at <= ?", (_now(),))
            if password_hash is None:
                db.execute(
                    "insert into sessions (token_hash, user_id, expires_at, aal) "
                    "values (?, ?, ?, ?)",
                    (token_hash, user_id, expires_at, aal),
                )
                return True
            added = db.execute(
                "insert into sessions (token_hash, user_id, expires_at, aal) "
                "select ?, id, ?, ? from users where id = ? and password_hash = ?",
                (token_hash, expires_at, aal, user_id, password_hash),
            )
            return added.rowcount == 1

    def rotate_session(self, old_hash: str, new_hash: str, expires_at: str, aal: str) -> bool:
        """End a live session and start its successor in one step (X-81e9a0ee3a)."""
        with self._db(write=True) as db:
            row = db.execute(
                "delete from sessions where token_hash = ? and expires_at > ? returning user_id",
                (old_hash, _now()),
            ).fetchone()
            if row is None:
                return False
            db.execute(
                "insert into sessions (token_hash, user_id, expires_at, aal) values (?, ?, ?, ?)",
                (new_hash, row["user_id"], expires_at, aal),
            )
            return True

    def session_user(self, token_hash: str) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute(
                "select u.id, u.email, s.aal, coalesce(f.verified, 0) as mfa "
                "from sessions s join users u on u.id = s.user_id "
                "left join mfa_factors f on f.user_id = u.id "
                "where s.token_hash = ? and s.expires_at > ?",
                (token_hash, _now()),
            ).fetchone()
            return dict(row) | {"mfa": bool(row["mfa"])} if row else None

    def set_session_aal(self, token_hash: str, aal: str) -> None:
        with self._db(write=True) as db:
            db.execute("update sessions set aal = ? where token_hash = ?", (aal, token_hash))

    def end_session(self, token_hash: str) -> None:
        with self._db(write=True) as db:
            db.execute("delete from sessions where token_hash = ?", (token_hash,))

    def end_sessions(self, user_id: str) -> None:
        with self._db(write=True) as db:
            db.execute("delete from sessions where user_id = ?", (user_id,))

    def set_password(self, user_id: str, password_hash: str) -> None:
        with self._db(write=True) as db:
            db.execute("update users set password_hash = ? where id = ?", (password_hash, user_id))

    def reset_password(self, user_id: str, password_hash: str) -> None:
        """Set a new password and end every session in one transaction (X-025a9417f5)."""
        with self._db(write=True) as db:
            db.execute("update users set password_hash = ? where id = ?", (password_hash, user_id))
            db.execute("delete from sessions where user_id = ?", (user_id,))

    def add_reset(self, token_hash: str, user_id: str, expires_at: str) -> None:
        with self._db(write=True) as db:
            db.execute("delete from password_resets where user_id = ?", (user_id,))
            db.execute(
                "insert into password_resets values (?, ?, ?)", (token_hash, user_id, expires_at)
            )

    def take_reset(self, token_hash: str) -> str | None:
        """The account a reset link belongs to, if it is still good; a link works once."""
        with self._db(write=True) as db:
            row = db.execute(
                "delete from password_resets where token_hash = ? returning user_id, expires_at",
                (token_hash,),
            ).fetchone()
        return str(row["user_id"]) if row and row["expires_at"] > _now() else None

    def mfa_factor(self, user_id: str) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute("select * from mfa_factors where user_id = ?", (user_id,)).fetchone()
            return dict(row) if row else None

    def set_mfa(self, user_id: str, secret: str) -> None:
        """Start enrolment; the factor counts only once a code confirms it."""
        with self._db(write=True) as db:
            db.execute(
                "insert into mfa_factors (user_id, secret) values (?, ?) on conflict (user_id) "
                "do update set secret = excluded.secret, verified = 0, last_step = 0",
                (user_id, secret),
            )

    def use_mfa_step(self, user_id: str, step: int) -> bool:
        """Record a code's time step; False if that step or a later one was already used."""
        with self._db(write=True) as db:
            done = db.execute(
                "update mfa_factors set verified = 1, last_step = ? "
                "where user_id = ? and last_step < ?",
                (step, user_id, step),
            )
            return done.rowcount == 1

    def delete_mfa(self, user_id: str) -> None:
        with self._db(write=True) as db:
            db.execute("delete from mfa_factors where user_id = ?", (user_id,))

    def find_user(self, project_id: str, email: str) -> str | None:
        found = self.user_by_email(email)
        return str(found["id"]) if found else None

    def role(self, project_id: str, user_id: str) -> str | None:
        with self._db() as db:
            row = db.execute(
                "select role from project_members where project_id = ? and user_id = ?",
                (project_id, user_id),
            ).fetchone()
            return str(row["role"]) if row else None

    def members(self, project_id: str) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(
                "select u.id as user_id, u.email, m.role from project_members m "
                "join users u on u.id = m.user_id where m.project_id = ? order by u.email",
                (project_id,),
            )
            return [dict(r) for r in rows]

    def delete_project(self, project_id: str) -> None:
        """Remove a project and everything that cascades from it. The audit log keeps its rows."""
        with self._db(write=True) as db:
            self._project(db, project_id)
            _audit(db, project_id, "project.deleted")
            db.execute("delete from projects where id = ?", (project_id,))

    def purge(self, chat_before: str, calls_before: str) -> dict[str, int]:
        """Retention: remove chat messages and model call logs older than the cutoffs (ISO
        times). Designs, versions and the audit log are kept until the project is deleted."""
        with self._db(write=True) as db:
            chat = db.execute("delete from chat_messages where created_at < ?", (chat_before,))
            calls = db.execute("delete from llm_calls where created_at < ?", (calls_before,))
            return {"chat_messages": chat.rowcount, "llm_calls": calls.rowcount}

    def delete_user(self, user_id: str) -> None:
        """Remove an account, its sessions and its memberships."""
        with self._db(write=True) as db:
            db.execute("delete from users where id = ?", (user_id,))

    def set_member(self, project_id: str, user_id: str, role: str | None) -> None:
        """Add, change or, with no role, remove a member. A project keeps an owner."""
        with self._db(write=True) as db:
            owners = {
                r["user_id"]
                for r in db.execute(
                    "select user_id from project_members where project_id = ? and role = 'owner'",
                    (project_id,),
                )
            }
            if role != "owner" and owners == {user_id}:
                raise Conflict("a project needs at least one owner")
            db.execute(
                "delete from project_members where project_id = ? and user_id = ?",
                (project_id, user_id),
            )
            if role:
                db.execute(
                    "insert into project_members values (?, ?, ?)", (project_id, user_id, role)
                )
            _audit(db, project_id, "member.changed", user_id=user_id, role=role)

    # -- audit log

    def record(self, project_id: str, action: str, **detail: Any) -> None:
        with self._db(write=True) as db:
            _audit(db, project_id, action, **detail)

    def audit_log(self, project_id: str) -> list[dict[str, Any]]:
        with self._db() as db:
            self._project(db, project_id)
            # The actor is a user id, or an email in rows written before X-ffab5de08f; either
            # way a deleted account shows as null.
            rows = db.execute(
                "select u.email as actor, a.action, a.detail, a.at from audit_log a "
                "left join users u on u.id = a.actor or u.email = a.actor "
                "where a.project_id = ? order by a.id",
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

    # -- lab results pasted back as blueprint evidence

    def add_lab_results(self, project_id: str, version: int, results: list[dict[str, Any]]) -> None:
        with self._db(write=True) as db:
            self._project(db, project_id)
            db.execute(
                "insert into lab_evidence (project_id, version, results, created_at) "
                "values (?, ?, ?, ?)",
                (project_id, version, json.dumps(results), _now()),
            )

    def lab_results(self, project_id: str) -> list[dict[str, Any]]:
        with self._db() as db:
            self._project(db, project_id)
            rows = db.execute(
                "select version, results, created_at from lab_evidence "
                "where project_id = ? order by id",
                (project_id,),
            )
            return [dict(r) | {"results": json.loads(r["results"])} for r in rows]

    def clear_lab_results(self, project_id: str) -> None:
        with self._db(write=True) as db:
            self._project(db, project_id)
            db.execute("delete from lab_evidence where project_id = ?", (project_id,))

    # -- comments on a design

    def add_comment(self, project_id: str, node_id: str | None, text: str) -> None:
        with self._db(write=True) as db:
            self._project(db, project_id)
            db.execute(
                "insert into comments (project_id, node_id, author, text, created_at) "
                "values (?, ?, ?, ?, ?)",
                (project_id, node_id, actor.get(), text, _now()),
            )

    def comments(self, project_id: str) -> list[dict[str, Any]]:
        """Oldest first. The author's email is null once their account is deleted."""
        with self._db() as db:
            self._project(db, project_id)
            rows = db.execute(
                "select c.id, c.node_id, u.email as author, c.text, c.resolved, c.created_at "
                "from comments c left join users u on u.id = c.author "
                "where c.project_id = ? order by c.id",
                (project_id,),
            )
            return [dict(r) | {"id": str(r["id"]), "resolved": bool(r["resolved"])} for r in rows]

    def resolve_comment(self, project_id: str, comment_id: str, resolved: bool) -> None:
        with self._db(write=True) as db:
            self._project(db, project_id)
            done = db.execute(
                "update comments set resolved = ? where project_id = ? and cast(id as text) = ?",
                (int(resolved), project_id, comment_id),
            )
            if done.rowcount == 0:
                raise NotFound(comment_id)

    def add_llm_call(self, project_id: str, call: dict[str, Any]) -> None:
        if unknown := set(call) - _CALL_COLUMNS:
            raise ValueError(f"unknown llm_calls columns: {sorted(unknown)}")
        row = call | {"project_id": project_id, "user_id": actor.get(), "created_at": _now()}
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

    def calls_since(self, since: str) -> list[dict[str, Any]]:
        """Every project's model calls from ``since`` (ISO time), for the operations view."""
        with self._db() as db:
            rows = db.execute("select * from llm_calls where created_at >= ? order by id", (since,))
            return [dict(r) for r in rows]

    def month_spend(self, project_id: str) -> Decimal:
        """Model cost this calendar month (UTC)."""
        with self._db() as db:
            rows = db.execute(
                "select cost_usd from llm_calls where project_id = ? and created_at >= ?",
                (project_id, _now()[:7]),
            )
            return sum((Decimal(r["cost_usd"]) for r in rows), Decimal(0))
