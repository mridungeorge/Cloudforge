"""Push a validated bundle to GitHub through a GitHub App (FR-17, brief section 12).

The person signs in with the app's OAuth flow. The token GitHub returns is limited to the
repositories where the app is installed *and* the person has access, and it lasts eight hours.
CloudForge keeps it only in an HTTP-only cookie in that person's browser; nothing is stored.

Configuration (server side, never committed): GITHUB_APP_CLIENT_ID, GITHUB_APP_CLIENT_SECRET and
GITHUB_APP_SLUG (for the install link). The app needs Contents and Pull requests: read and write.
"""

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol

API = "https://api.github.com"
OAUTH = "https://github.com/login/oauth"
REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")
TIMEOUT = 30


class GitHubError(Exception):
    def __init__(self, status: int, message: str) -> None:
        self.status = status
        self.message = message
        super().__init__(f"GitHub answered {status}: {message}")


class Transport(Protocol):
    def send(self, method: str, url: str, token: str | None, body: Any = None) -> Any: ...


class _Http:
    def send(self, method: str, url: str, token: str | None, body: Any = None) -> Any:
        headers = {
            "accept": "application/json"
            if url.startswith(OAUTH)
            else "application/vnd.github+json",
            "user-agent": "CloudForge",
            "x-github-api-version": "2022-11-28",
        }
        if token:
            headers["authorization"] = f"Bearer {token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["content-type"] = "application/json"
        request = urllib.request.Request(url, data, headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                text = response.read().decode()
        except urllib.error.HTTPError as error:
            try:
                detail = json.loads(error.read().decode()).get("message", "")
            except (ValueError, AttributeError):
                detail = ""
            raise GitHubError(error.code, str(detail) or "request refused") from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise GitHubError(0, "GitHub cannot be reached") from error
        return json.loads(text) if text else None


transport: Transport = _Http()


def configured() -> bool:
    return bool(
        os.environ.get("GITHUB_APP_CLIENT_ID") and os.environ.get("GITHUB_APP_CLIENT_SECRET")
    )


def install_url() -> str | None:
    slug = os.environ.get("GITHUB_APP_SLUG")
    return f"https://github.com/apps/{urllib.parse.quote(slug)}/installations/new" if slug else None


def authorize_url(state: str, redirect_uri: str) -> str:
    query = {
        "client_id": os.environ["GITHUB_APP_CLIENT_ID"],
        "redirect_uri": redirect_uri,
        "state": state,
        "allow_signup": "false",
    }
    return f"{OAUTH}/authorize?{urllib.parse.urlencode(query)}"


def exchange(code: str, redirect_uri: str, http: Transport | None = None) -> tuple[str, int]:
    """Swap the OAuth code for a user token and how many seconds it lasts."""
    answer = (http or transport).send(
        "POST",
        f"{OAUTH}/access_token",
        None,
        {
            "client_id": os.environ["GITHUB_APP_CLIENT_ID"],
            "client_secret": os.environ["GITHUB_APP_CLIENT_SECRET"],
            "code": code,
            "redirect_uri": redirect_uri,
        },
    )
    if not answer or "access_token" not in answer:
        raise GitHubError(400, str((answer or {}).get("error_description", "sign-in failed")))
    return str(answer["access_token"]), int(answer.get("expires_in") or 28800)


def repositories(token: str, http: Transport | None = None) -> list[str]:
    """Repositories the app may write to on this person's behalf."""
    http = http or transport
    found: list[str] = []
    for installation in http.send("GET", f"{API}/user/installations", token)["installations"]:
        answer = http.send(
            "GET", f"{API}/user/installations/{installation['id']}/repositories?per_page=100", token
        )
        found += [r["full_name"] for r in answer["repositories"]]
    return sorted(set(found))


def check_repo(repo: str) -> str:
    if not REPO.fullmatch(repo) or ".." in repo:
        raise ValueError("give the repository as owner/name")
    return repo


def check_branch(branch: str) -> str:
    bad = (
        not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", branch)
        or ".." in branch
        or branch.startswith(("/", "-", "."))
        or branch.endswith(("/", ".", ".lock"))
        or "//" in branch
    )
    if bad:
        raise ValueError("use a branch name of letters, digits, '.', '_', '-' and '/'")
    return branch


@dataclass(frozen=True)
class Pushed:
    repo: str
    branch: str
    commit_url: str
    pull_request_url: str | None


def push(
    token: str,
    repo: str,
    branch: str,
    files: dict[str, str],
    message: str,
    pull_request: bool,
    http: Transport | None = None,
) -> Pushed:
    """One commit with every file, on a new branch from the default branch, and optionally a
    pull request. Files already in the repository that the bundle does not have are kept."""
    http = http or transport
    base = f"{API}/repos/{check_repo(repo)}"
    check_branch(branch)
    default = http.send("GET", base, token)["default_branch"]
    try:
        head = http.send("GET", f"{base}/git/ref/heads/{urllib.parse.quote(default)}", token)
    except GitHubError as error:
        if error.status == 409:  # an empty repository has no branch to start from
            raise GitHubError(
                409, "add a first commit, such as a README, to the repository"
            ) from error
        raise
    parent = head["object"]["sha"]
    base_tree = http.send("GET", f"{base}/git/commits/{parent}", token)["tree"]["sha"]
    entries = [
        {"path": path, "mode": "100644", "type": "blob", "content": text}
        for path, text in sorted(files.items())
    ]
    tree = http.send("POST", f"{base}/git/trees", token, {"base_tree": base_tree, "tree": entries})
    commit = http.send(
        "POST",
        f"{base}/git/commits",
        token,
        {"message": message, "tree": tree["sha"], "parents": [parent]},
    )
    http.send(
        "POST", f"{base}/git/refs", token, {"ref": f"refs/heads/{branch}", "sha": commit["sha"]}
    )
    url = None
    if pull_request:
        opened = http.send(
            "POST",
            f"{base}/pulls",
            token,
            {"title": message.splitlines()[0], "head": branch, "base": default, "body": message},
        )
        url = opened["html_url"]
    return Pushed(repo, branch, commit["html_url"], url)
