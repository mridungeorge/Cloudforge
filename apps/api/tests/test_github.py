"""GitHub push of validated bundles through a GitHub App, against a fake GitHub.
Covers FR-17 (the GitHub half)."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from cloudforge import auth, export_api, github
from cloudforge.main import app
from cloudforge.projects import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient

from tests.test_export import finished, pipeline, project

TOKEN = "ghu_" + "x" * 36  # a stand-in, never a real token


class FakeGitHub:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str | None, Any]] = []
        self.refs: set[str] = set()

    def send(self, method: str, url: str, token: str | None, body: Any = None) -> Any:
        self.calls.append((method, url, token, body))
        path = urlparse(url).path
        if url.startswith("https://github.com/login/oauth/access_token"):
            return {"access_token": TOKEN, "expires_in": 28800, "token_type": "bearer"}
        if path == "/user/installations":
            return {"installations": [{"id": 7}]}
        if path == "/user/installations/7/repositories":
            return {"repositories": [{"full_name": "ann/infra"}]}
        if path == "/repos/ann/infra":
            return {"default_branch": "main"}
        if path == "/repos/ann/infra/git/ref/heads/main":
            return {"object": {"sha": "base-commit"}}
        if path == "/repos/ann/infra/git/commits/base-commit":
            return {"tree": {"sha": "base-tree"}}
        if path == "/repos/ann/infra/git/trees":
            return {"sha": "new-tree"}
        if path == "/repos/ann/infra/git/commits":
            return {
                "sha": "new-commit",
                "html_url": "https://github.com/ann/infra/commit/new-commit",
            }
        if path == "/repos/ann/infra/git/refs":
            if body["ref"] in self.refs:
                raise github.GitHubError(422, "Reference already exists")
            self.refs.add(body["ref"])
            return {}
        if path == "/repos/ann/infra/pulls":
            return {"html_url": "https://github.com/ann/infra/pull/1"}
        raise github.GitHubError(404, f"unexpected {method} {path}")


def test_push_commits_on_a_new_branch_and_opens_a_pull_request() -> None:
    fake = FakeGitHub()
    files = {"infra/main.tf": "terraform {}\n", "cloudforge.json": "{}\n"}
    done = github.push(TOKEN, "ann/infra", "cloudforge/p-v1", files, "Bundle v1", True, fake)
    assert done.pull_request_url == "https://github.com/ann/infra/pull/1"
    tree = next(c for c in fake.calls if c[1].endswith("/git/trees"))[3]
    assert tree["base_tree"] == "base-tree"
    assert {e["path"] for e in tree["tree"]} == set(files)
    assert all(e["mode"] == "100644" and e["type"] == "blob" for e in tree["tree"])
    commit = next(c for c in fake.calls if c[1].endswith("/git/commits"))[3]
    assert commit["parents"] == ["base-commit"]
    assert all(c[2] == TOKEN for c in fake.calls)
    with pytest.raises(github.GitHubError, match="already exists"):
        github.push(TOKEN, "ann/infra", "cloudforge/p-v1", files, "again", False, fake)


@pytest.mark.parametrize("repo", ["ann", "ann/infra/x", "../infra", "ann/in fra", ""])
def test_bad_repository_names_are_refused(repo: str) -> None:
    with pytest.raises(ValueError):
        github.push(TOKEN, repo, "b", {"a": "b"}, "m", False, FakeGitHub())


@pytest.mark.parametrize("branch", ["", "a..b", "/a", "a.lock", "a b", "x" * 101, "-a"])
def test_bad_branch_names_are_refused(branch: str) -> None:
    with pytest.raises(ValueError):
        github.push(TOKEN, "ann/infra", branch, {"a": "b"}, "m", False, FakeGitHub())


@pytest.fixture
def connected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, FakeGitHub]]:
    monkeypatch.setenv("GITHUB_APP_CLIENT_ID", "Iv1.test")
    monkeypatch.setenv("GITHUB_APP_CLIENT_SECRET", "test-secret-placeholder")
    monkeypatch.setenv("GITHUB_APP_SLUG", "cloudforge-test")
    fake = FakeGitHub()
    monkeypatch.setattr(github, "transport", fake)
    store = Store(tmp_path / "gh.db")
    app.dependency_overrides[get_store] = lambda: store
    client = TestClient(app, base_url="https://testserver")
    status = client.get("/v1/github/status").json()
    assert status == {
        "configured": True,
        "connected": False,
        "install_url": "https://github.com/apps/cloudforge-test/installations/new",
    }
    start = client.get("/v1/github/login?return_to=/p/abc", follow_redirects=False)
    assert start.status_code == 307
    sent = parse_qs(urlparse(start.headers["location"]).query)
    assert sent["client_id"] == ["Iv1.test"]
    forged = client.get("/v1/github/callback?code=c&state=wrong", follow_redirects=False)
    assert forged.status_code == 400
    back = client.get(
        f"/v1/github/callback?code=c&state={sent['state'][0]}", follow_redirects=False
    )
    assert back.status_code == 307 and back.headers["location"].endswith("/p/abc")
    assert TOKEN not in back.text
    assert client.get("/v1/github/status").json()["connected"] is True
    yield client, fake
    app.dependency_overrides.clear()


def test_only_a_validated_bundle_is_pushed(
    connected: tuple[TestClient, FakeGitHub], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, fake = connected
    assert client.get("/v1/github/repos").json() == ["ann/infra"]
    pid = project(client)
    body = {"repo": "ann/infra", "branch": "cloudforge/test", "pull_request": True}

    monkeypatch.setattr(export_api, "run_pipeline", pipeline(("checkov", 1)))
    failed = client.post(f"/v1/projects/{pid}/export").json()["id"]
    finished(client, failed)
    assert client.post(f"/v1/exports/{failed}/github", json=body).status_code == 409

    monkeypatch.setattr(export_api, "run_pipeline", pipeline(("checkov", 0)))
    passed = client.post(f"/v1/projects/{pid}/export").json()["id"]
    finished(client, passed)
    pushed = client.post(f"/v1/exports/{passed}/github", json=body)
    assert pushed.status_code == 200, pushed.text
    assert pushed.json()["pull_request_url"] == "https://github.com/ann/infra/pull/1"
    tree = next(c for c in fake.calls if c[1].endswith("/git/trees"))[3]
    paths = {e["path"] for e in tree["tree"]}
    assert "VALIDATION.txt" in paths and "cloudforge.json" in paths
    audit = client.get(f"/v1/projects/{pid}/audit").json()
    assert any(a["action"] == "export.pushed" for a in audit)
    again = client.post(f"/v1/exports/{passed}/github", json=body)
    assert again.status_code == 409  # the branch exists; GitHub's reason is passed on


def test_without_a_connection_a_push_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_APP_CLIENT_ID", "Iv1.test")
    monkeypatch.setenv("GITHUB_APP_CLIENT_SECRET", "test-secret-placeholder")
    monkeypatch.setattr(export_api, "run_pipeline", pipeline(("checkov", 0)))
    store = Store(tmp_path / "gh2.db")
    app.dependency_overrides[get_store] = lambda: store
    client = TestClient(app)
    pid = project(client)
    job = client.post(f"/v1/projects/{pid}/export").json()["id"]
    finished(client, job)
    refused = client.post(f"/v1/exports/{job}/github", json={"repo": "ann/infra", "branch": "b"})
    assert refused.status_code == 401
    app.dependency_overrides.clear()


def test_a_github_connection_belongs_to_the_user_who_made_it(
    connected: tuple[TestClient, FakeGitHub],
) -> None:
    """A shared browser keeps the cookie after sign-out (security audit F-a1c5496e77)."""
    client, _ = connected
    assert client.get("/v1/github/repos").status_code == 200
    app.dependency_overrides[auth.current_user] = lambda: auth.User(
        id="someone-else", email="other@example.com"
    )
    assert client.get("/v1/github/status").json()["connected"] is False
    assert client.get("/v1/github/repos").status_code == 401
