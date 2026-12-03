"""The API against a running local Supabase: Auth, row level security and the SQL functions.

Skipped unless CLOUDFORGE_SUPABASE_TEST is set. Run with `python tasks.py supabase-test`.
"""

import json
import os
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from cloudforge import auth, export_api
from cloudforge.generate.pipeline import StepResult
from cloudforge.main import app
from cloudforge.projects_store import get_store
from cloudforge.supabase import SupabaseStore, signed_in
from fastapi.testclient import TestClient

pytestmark = pytest.mark.skipif(
    not os.environ.get("CLOUDFORGE_SUPABASE_TEST"), reason="needs a running local Supabase"
)

PASSWORD = "correct horse battery"
ADD = {"op": "add_node", "id": "jobs", "kind": "queue", "name": "Jobs"}


@pytest.fixture(autouse=True)
def real_supabase(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("CLOUDFORGE_LOGINS_PER_HOUR", "1000")
    app.dependency_overrides.clear()
    get_store.cache_clear()
    assert isinstance(get_store(), SupabaseStore), "SUPABASE_URL is not set"
    yield
    get_store.cache_clear()


def email() -> str:
    return f"t{uuid.uuid4().hex[:12]}@example.com"


def person(address: str | None = None) -> tuple[TestClient, str]:
    address = address or email()
    client = TestClient(app)
    response = client.post("/v1/auth/signup", json={"email": address, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return client, address


def project(client: TestClient, ir: Any = None) -> str:
    body = {"name": "p"} if ir is None else {"name": "p", "ir": ir}
    response = client.post("/v1/projects", json=body)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def edit(client: TestClient, pid: str, base: int, *ops: dict[str, Any]) -> Any:
    return client.post(f"/v1/projects/{pid}/ops", json={"base_version": base, "ops": list(ops)})


def test_sign_in_and_out() -> None:
    client, address = person()
    assert client.get("/v1/auth/me").json()["email"] == address
    again = client.post("/v1/auth/signup", json={"email": address, "password": PASSWORD})
    assert again.status_code == 409
    client.post("/v1/auth/logout")
    assert client.get("/v1/auth/me").status_code == 401
    wrong = {"email": address, "password": "x" * 20}
    assert client.post("/v1/auth/login", json=wrong).status_code == 401
    right = {"email": address, "password": PASSWORD}
    assert client.post("/v1/auth/login", json=right).status_code == 200
    assert client.get("/v1/auth/me").status_code == 200


def test_an_expired_token_is_renewed_from_the_refresh_token() -> None:
    client, address = person()
    client.cookies.delete(auth.COOKIE)
    client.cookies.set(auth.COOKIE, "not-a-token")
    response = client.get("/v1/auth/me")
    assert response.status_code == 200 and response.json()["email"] == address
    assert auth.COOKIE in response.headers["set-cookie"]


def test_a_forged_token_is_refused() -> None:
    client = TestClient(app)
    client.cookies.set(auth.COOKIE, "not-a-token")
    assert client.get("/v1/projects").status_code == 401


def test_versions_undo_redo_layout_and_audit() -> None:
    client, address = person()
    pid = project(client)
    assert edit(client, pid, 1, ADD).json()["version"] == 2
    assert edit(client, pid, 1, ADD).status_code == 409

    layout = {"jobs": {"x": 12.5, "y": 3}}
    assert client.put(f"/v1/projects/{pid}/versions/2/layout", json=layout).status_code == 204
    assert client.get(f"/v1/projects/{pid}").json()["layout"] == layout
    assert client.put(f"/v1/projects/{pid}/versions/9/layout", json=layout).status_code == 404

    undone = client.post(f"/v1/projects/{pid}/undo").json()
    assert undone["version"] == 1 and undone["can_redo"] and not undone["can_undo"]
    assert client.post(f"/v1/projects/{pid}/redo").json()["version"] == 2
    assert [v["parent"] for v in client.get(f"/v1/projects/{pid}/versions").json()] == [None, 1]

    log = client.get(f"/v1/projects/{pid}/audit").json()
    assert [e["action"] for e in log] == [
        "project.created",
        "ir_version.created",
        "ir_version.undone",
        "ir_version.redone",
    ]
    assert {e["actor"] for e in log} == {address}


def test_another_persons_project_does_not_exist() -> None:
    (owner, _), (stranger, _) = person(), person()
    pid = project(owner)
    assert pid not in [p["id"] for p in stranger.get("/v1/projects").json()]
    for url in (pid, f"{pid}/versions", f"{pid}/audit", f"{pid}/chat", f"{pid}/members"):
        assert stranger.get(f"/v1/projects/{url}").status_code == 404, url
    assert edit(stranger, pid, 1, ADD).status_code == 404
    assert stranger.get("/v1/projects/not-a-uuid").status_code == 404


def test_the_database_itself_refuses_a_stranger() -> None:
    """Row level security holds even if the API forgot to check."""
    (owner, _), (stranger, _) = person(), person()
    pid = project(owner)
    store = get_store()
    assert isinstance(store, SupabaseStore)
    token = signed_in.set((stranger.cookies[auth.COOKIE], "unused"))
    try:
        assert pid not in [p.id for p in store.list_projects("unused")]
        with pytest.raises(Exception, match="no such project"):
            store.undo(pid)
        with pytest.raises(Exception, match="no such project"):
            store.members(pid)
    finally:
        signed_in.reset(token)


def test_roles_and_members(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export_api, "run_pipeline", lambda f, r: [StepResult("fmt", 0, "")])
    (owner, owner_email), (viewer, viewer_email) = person(), person()
    pid = project(owner)
    add = {"email": viewer_email.upper(), "role": "viewer"}
    members = owner.put(f"/v1/projects/{pid}/members", json=add)
    assert members.status_code == 200, members.text
    assert {m["email"]: m["role"] for m in members.json()} == {
        owner_email: "owner",
        viewer_email: "viewer",
    }
    assert viewer.get(f"/v1/projects/{pid}").status_code == 200
    assert edit(viewer, pid, 1, ADD).status_code == 403
    assert viewer.put(f"/v1/projects/{pid}/members", json=add).status_code == 403

    me = owner.get("/v1/auth/me").json()["id"]
    assert owner.delete(f"/v1/projects/{pid}/members/{me}").status_code == 409
    nobody = {"email": email(), "role": "editor"}
    assert owner.put(f"/v1/projects/{pid}/members", json=nobody).status_code == 404
    other = viewer.get("/v1/auth/me").json()["id"]
    assert owner.delete(f"/v1/projects/{pid}/members/{other}").status_code == 204
    assert viewer.get(f"/v1/projects/{pid}").status_code == 404
    actions = [e["action"] for e in owner.get(f"/v1/projects/{pid}/audit").json()]
    assert actions.count("member.changed") == 2


def test_export_is_audited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export_api, "run_pipeline", lambda f, r: [StepResult("fmt", 0, "")])
    client, address = person()
    ir = json.loads((Path(__file__).parent / "golden" / "serverless_api.json").read_text("utf-8"))
    pid = project(client, ir)
    assert client.post(f"/v1/projects/{pid}/export").status_code == 202
    log = client.get(f"/v1/projects/{pid}/audit").json()
    assert (log[-1]["action"], log[-1]["actor"]) == ("export.created", address)


def test_chat_history_and_model_spend() -> None:
    client, _ = person()
    pid = project(client)
    store = get_store()
    user_id = client.get("/v1/auth/me").json()["id"]
    token = signed_in.set((client.cookies[auth.COOKIE], user_id))
    try:
        trace = uuid.uuid4().hex
        store.add_message(pid, "user", "a docs site", trace, 1, 1)
        store.add_message(pid, "assistant", "Done.", trace, 1, 2)
        call = {
            "trace_id": trace,
            "task": "architect_turn",
            "model": "claude-opus-5-5",
            "prompt_version": "architect_turn.v1",
            "ir_version_before": 1,
            "ir_version_after": 2,
            "cost_usd": Decimal("0.012345"),
            "tool_calls": [{"name": "x", "ok": True}],
            "used_fallback": False,
        }
        store.add_llm_call(pid, call)
        store.add_llm_call(pid, call)
        assert [m["author"] for m in store.messages(pid)] == ["user", "assistant"]
        assert store.month_spend(pid) == Decimal("0.024690")
        assert Decimal(store.llm_calls(pid)[0]["cost_usd"]) == Decimal("0.012345")
    finally:
        signed_in.reset(token)
    history = client.get(f"/v1/projects/{pid}/chat").json()
    assert history[1]["text"] == "Done." and history[1]["version_after"] == 2
