"""SQLite and Postgres behave the same (NFR-05, NFR-13). The Postgres half needs a throwaway
database in CLOUDFORGE_TEST_DATABASE_URL, whose tables it drops; CI provides one."""

import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest
from cloudforge.ir.models import ArchitectureIR
from cloudforge.postgres import TABLES, PostgresStore, Row
from cloudforge.store import Conflict, NotFound, Store, actor

URL = os.environ.get("CLOUDFORGE_TEST_DATABASE_URL", "")
needs_postgres = pytest.mark.skipif(not URL, reason="CLOUDFORGE_TEST_DATABASE_URL is not set")


@pytest.fixture
def postgres() -> Iterator[PostgresStore]:
    with psycopg.connect(URL) as db:
        for table in (*TABLES, "copied_file"):
            db.execute(f"drop table if exists {table} cascade".encode())
    store = PostgresStore(URL, pool_size=4)
    yield store
    store.close()


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=needs_postgres)])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Store:
    if request.param == "sqlite":
        return Store(tmp_path / "contract.db")
    made: Store = request.getfixturevalue("postgres")
    return made


@pytest.fixture
def ir(three_tier: dict[str, Any]) -> ArchitectureIR:
    return ArchitectureIR.model_validate(three_tier)


def test_versions_move_the_head_and_never_change(store: Store, ir: ArchitectureIR) -> None:
    owner = store.add_user("a@example.com", "hash")
    made = store.create("shop", ir, owner)
    second = store.append(made.id, 1, ir)
    assert (second.version, second.can_undo, second.can_redo) == (2, True, False)
    with pytest.raises(Conflict):
        store.append(made.id, 1, ir)
    assert store.undo(made.id).version == 1
    assert store.redo(made.id).version == 2
    store.set_layout(made.id, 2, {"web": {"x": 1}})
    assert store.get(made.id).layout == {"web": {"x": 1}}
    assert [v.parent for v in store.versions(made.id)] == [None, 1]
    assert store.version_ir(made.id, 1) == ir
    with pytest.raises(NotFound):
        store.version_ir(made.id, 9)
    with pytest.raises(Exception, match="immutable"), store._db(write=True) as db:
        db.execute("update versions set document = '{}' where project_id = ?", (made.id,))
    assert store.version_ir(made.id, 1) == ir


def test_only_members_see_a_project_and_one_owner_stays(store: Store, ir: ArchitectureIR) -> None:
    owner, other = store.add_user("a@example.com", "h"), store.add_user("b@example.com", "h")
    made = store.create("shop", ir, owner)
    assert [(p.id, p.domain) for p in store.list_projects(owner)] == [(made.id, "cloud")]
    assert store.list_projects(other) == [] and store.role(made.id, other) is None
    store.set_member(made.id, other, "viewer")
    assert store.role(made.id, other) == "viewer"
    assert [m["email"] for m in store.members(made.id)] == ["a@example.com", "b@example.com"]
    with pytest.raises(Conflict):
        store.set_member(made.id, owner, None)
    store.delete_user(other)
    assert [m["user_id"] for m in store.members(made.id)] == [owner]


def test_accounts_sessions_and_resets(store: Store) -> None:
    user = store.add_user("a@example.com", "h1")
    with pytest.raises(Conflict):
        store.add_user("a@example.com", "h2")
    future, past = "2999-01-01T00:00:00+00:00", "2000-01-01T00:00:00+00:00"
    store.add_session("live", user, future)
    store.add_session("old", user, past)
    assert store.session_user("live") == {
        "id": user, "email": "a@example.com", "aal": "aal1", "mfa": False}  # fmt: skip
    assert store.session_user("old") is None
    store.set_mfa(user, "s1")
    assert store.use_mfa_step(user, 58_000_000) and not store.use_mfa_step(user, 58_000_000)
    store.set_session_aal("live", "aal2")
    found = store.session_user("live")
    assert found and found["aal"] == "aal2" and found["mfa"] is True
    store.set_mfa(user, "s2")  # enrolling again starts unconfirmed
    factor = store.mfa_factor(user)
    assert factor and (factor["secret"], factor["verified"], factor["last_step"]) == ("s2", 0, 0)
    store.delete_mfa(user)
    assert store.mfa_factor(user) is None
    store.add_reset("r1", user, future)
    assert store.take_reset("r1") == user and store.take_reset("r1") is None
    store.add_reset("r2", user, past)
    assert store.take_reset("r2") is None
    store.set_password(user, "h3")
    row = store.user_by_email("a@example.com")
    assert row and row["password_hash"] == "h3"
    store.end_sessions(user)
    assert store.session_user("live") is None


def test_chat_calls_evidence_and_the_audit_log(store: Store, ir: ArchitectureIR) -> None:
    made = store.create("shop", ir, store.add_user("a@example.com", "h"))
    token = actor.set("someone")
    try:
        # The zero byte is what Postgres refuses and SQLite keeps; neither may fail the request.
        store.add_message(made.id, "user", "100% sure? naïve 日本\x00", "t", 1, 1)
        call = {"trace_id": "t", "task": "architect_turn", "model": "m", "cost_usd": "0.25",
                "used_fallback": True, "tool_calls": [{"name": "x"}]}  # fmt: skip
        store.add_llm_call(made.id, call)
        store.add_llm_call(made.id, call)
    finally:
        actor.reset(token)
    assert store.messages(made.id)[0]["text"].startswith("100% sure? naïve 日本")
    calls = store.llm_calls(made.id)
    assert [c["used_fallback"] for c in calls] == [1, 1] and calls[0]["user_id"] == "someone"
    assert store.month_spend(made.id) == Decimal("0.50")
    assert len(store.calls_since("2000")) == 2 and store.calls_since("2999") == []
    store.add_lab_results(made.id, 1, [{"ok": True}])
    assert store.lab_results(made.id)[0]["results"] == [{"ok": True}]
    store.clear_lab_results(made.id)
    assert store.lab_results(made.id) == []
    assert store.purge("2999", "2000") == {"chat_messages": 1, "llm_calls": 0}
    for change in ("delete from audit_log", "update audit_log set actor = 'x'"):
        with pytest.raises(Exception, match="append-only"), store._db(write=True) as db:
            db.execute(change)
    store.delete_project(made.id)
    with pytest.raises(NotFound):
        store.get(made.id)
    with store._db() as db:
        actions = [r["action"] for r in db.execute("select action from audit_log order by id")]
    assert actions == ["project.created", "project.deleted"]


def test_an_error_saves_nothing(store: Store) -> None:
    with pytest.raises(RuntimeError), store._db(write=True) as db:
        db.execute("insert into users values ('u', 'x@example.com', 'h', '2026')")
        raise RuntimeError
    assert store.user_by_email("x@example.com") is None


def test_two_edits_of_one_version_cannot_both_win(store: Store, ir: ArchitectureIR) -> None:
    made = store.create("shop", ir, store.add_user("a@example.com", "h"))

    def edit(_: int) -> bool:
        try:
            store.append(made.id, 1, ir)
        except Conflict:
            return False
        return True

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(edit, range(16))) == 1
    assert store.get(made.id).version == 2


@needs_postgres
def test_a_sqlite_store_is_copied_once(
    postgres: PostgresStore, tmp_path: Path, ir: ArchitectureIR
) -> None:
    path = tmp_path / "live.db"
    old = Store(path)
    owner = old.add_user("a@example.com", "hash")
    made = old.create("shop", ir, owner)
    old.append(made.id, 1, ir)
    old.add_message(made.id, "user", "hello", "t", 1, 2)
    before = path.read_bytes()
    copied = postgres.copy_from(path)
    assert (copied["users"], copied["versions"], copied["audit_log"]) == (1, 2, 2)
    assert path.read_bytes() == before
    assert postgres.get(made.id) == old.get(made.id)
    assert postgres.user_by_email("a@example.com") == old.user_by_email("a@example.com")
    assert postgres.audit_log(made.id) == old.audit_log(made.id)
    postgres.add_message(made.id, "assistant", "hi", "t", 2, 2)  # ids carry on after the copy
    assert [m["text"] for m in postgres.messages(made.id)] == ["hello", "hi"]
    assert postgres.copy_from(path) == {}  # it has data now, so a rerun changes nothing
    old.add_user("late@example.com", "h")  # saved to the old file after the copy
    with pytest.raises(RuntimeError, match="changed after"):
        postgres.copy_from(path)
    assert postgres.user_by_email("late@example.com") is None


@needs_postgres
def test_starting_twice_keeps_the_data(postgres: PostgresStore) -> None:
    postgres.add_user("a@example.com", "h")
    again = PostgresStore(URL, pool_size=1)
    try:
        assert again.user_by_email("a@example.com")
    finally:
        again.close()


def test_rows_read_like_sqlite_rows() -> None:
    row = Row(["id", "n"], ["a", 2])
    (first, second) = row
    assert (first, second, row["n"], row[0], dict(row)) == ("a", 2, 2, "a", {"id": "a", "n": 2})


def test_store_sql_has_no_character_the_postgres_rewrite_would_damage() -> None:
    """postgres.py turns every ? into a placeholder and % would start one."""
    source = (Path(__file__).parents[1] / "cloudforge" / "store.py").read_text("utf-8")
    assert "%" not in source


@needs_postgres
def test_an_empty_sqlite_store_can_be_copied_on_every_release(
    postgres: PostgresStore, tmp_path: Path
) -> None:
    """The first copy on Google Cloud moved no rows, and the next release failed (2026-12-21)."""
    path = tmp_path / "empty.db"
    Store(path)
    assert postgres.copy_from(path)["users"] == 0
    assert postgres.copy_from(path) == {}


def test_comments_belong_to_a_project_and_outlive_their_author(
    store: Store, ir: ArchitectureIR
) -> None:
    owner, other = store.add_user("a@example.com", "h"), store.add_user("b@example.com", "h")
    made, elsewhere = store.create("shop", ir, owner), store.create("other", ir, owner)
    token = actor.set(other)
    try:
        store.add_comment(made.id, "web", "Why two?")
        store.add_comment(made.id, None, "Looks good")
    finally:
        actor.reset(token)
    first, second = store.comments(made.id)
    assert (first["node_id"], first["author"], first["text"]) == (
        "web",
        "b@example.com",
        "Why two?",
    )
    assert second["node_id"] is None and second["resolved"] is False
    store.resolve_comment(made.id, first["id"], True)
    assert [c["resolved"] for c in store.comments(made.id)] == [True, False]
    with pytest.raises(NotFound):  # another project's comment
        store.resolve_comment(elsewhere.id, first["id"], True)
    store.delete_user(other)
    assert [c["author"] for c in store.comments(made.id)] == [None, None]
    store.delete_project(made.id)
    with pytest.raises(NotFound):
        store.comments(made.id)
