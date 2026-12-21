"""Routes for GitHub push (FR-17). See cloudforge.github for the design."""

import hmac
import re
import secrets

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from cloudforge import github, ratelimit
from cloudforge.account_api import web_url
from cloudforge.auth import CurrentUser, User, check_role, secure_cookies
from cloudforge.export_api import _job, bundle_files
from cloudforge.projects_store import StoreDep

router = APIRouter(prefix="/v1")
TOKEN_COOKIE = "cf_github"
STATE_COOKIE = "cf_gh_state"
RETURN = re.compile(r"/(?!/)[A-Za-z0-9/_-]{0,200}")


def _callback() -> str:
    # The browser reaches the API through the web app's /api proxy.
    return f"{web_url()}/api/v1/github/callback"


def _owned(request: Request, user: User) -> str | None:
    """The token, only for the CloudForge user who connected it: the cookie is "<user id>|<token>",
    so after a sign-out on a shared browser the next person cannot use it."""
    owner, _, token = request.cookies.get(TOKEN_COOKIE, "").partition("|")
    return token if token and hmac.compare_digest(owner, user.id) else None


def _token(request: Request, user: User) -> str:
    token = _owned(request, user)
    if not token:
        raise HTTPException(401, "connect GitHub first")
    return token


def _refused(error: github.GitHubError) -> HTTPException:
    if error.status == 401:
        return HTTPException(401, "connect GitHub again; the sign-in has expired")
    if error.status in (403, 404):
        return HTTPException(
            403, "the CloudForge app cannot write to that repository; install it there first"
        )
    if error.status in (409, 422):
        return HTTPException(409, error.message)
    return HTTPException(502, "GitHub could not be reached; try again")


class Status(BaseModel):
    configured: bool
    connected: bool
    install_url: str | None


@router.get("/github/status")
def status(request: Request, user: CurrentUser) -> Status:
    return Status(
        configured=github.configured(),
        connected=_owned(request, user) is not None,
        install_url=github.install_url(),
    )


@router.get("/github/login")
def login(request: Request, user: CurrentUser, return_to: str = "/") -> RedirectResponse:
    if not github.configured():
        raise HTTPException(503, "GitHub push is not set up on this server")
    if not RETURN.fullmatch(return_to):
        return_to = "/"
    state = secrets.token_urlsafe(24)
    response = RedirectResponse(github.authorize_url(state, _callback()), status_code=307)
    # Lax, so the browser sends it back when GitHub redirects here; it only guards the callback.
    response.set_cookie(
        STATE_COOKIE,
        f"{state}|{user.id}|{return_to}",
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=secure_cookies(request),
        path="/",
    )
    return response


@router.get("/github/callback")
def callback(request: Request, code: str = "", state: str = "") -> RedirectResponse:
    """GitHub sends the browser here after sign-in. The session cookie is strict, so this
    route checks the state cookie instead of a session."""
    expected, _, rest = request.cookies.get(STATE_COOKIE, "").partition("|")
    user_id, _, return_to = rest.partition("|")
    if not (code and state and expected and user_id and hmac.compare_digest(state, expected)):
        raise HTTPException(400, "this GitHub sign-in did not start here; try again")
    try:
        token, seconds = github.exchange(code, _callback())
    except github.GitHubError as error:
        raise HTTPException(400, "GitHub sign-in failed; try again") from error
    response = RedirectResponse(return_to if RETURN.fullmatch(return_to) else "/", status_code=307)
    response.delete_cookie(STATE_COOKIE, path="/")
    response.set_cookie(
        TOKEN_COOKIE,
        f"{user_id}|{token}",
        max_age=min(seconds, 8 * 3600),
        httponly=True,
        samesite="strict",
        secure=secure_cookies(request),
        path="/",
    )
    return response


@router.post("/github/logout", status_code=204)
def disconnect(user: CurrentUser) -> Response:
    response = Response(status_code=204)
    response.delete_cookie(TOKEN_COOKIE, path="/")
    return response


@router.get("/github/repos")
def repos(request: Request, user: CurrentUser) -> list[str]:
    try:
        return github.repositories(_token(request, user))
    except github.GitHubError as error:
        raise _refused(error) from error


class PushRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repo: str = Field(max_length=140)
    branch: str = Field(max_length=100)
    pull_request: bool = True


class PushResult(BaseModel):
    repo: str
    branch: str
    commit_url: str
    pull_request_url: str | None


@router.post("/exports/{job_id}/github")
def push(
    job_id: str, body: PushRequest, request: Request, user: CurrentUser, store: StoreDep
) -> PushResult:
    job = _job(job_id)
    check_role(store, job.project_id, user, "editor")
    if job.status.status != "passed":
        raise HTTPException(409, "only a bundle that passed validation can be pushed")
    token = _token(request, user)
    ratelimit.check("export", user.id)
    message = (
        f"CloudForge bundle: design version {job.status.version} for {job.status.cloud}\n\n"
        "Validated with static checks and mocked plans only; not yet applied to an account.\n"
        f"Export {job.status.id}, pushed by {user.email}."
    )
    try:
        done = github.push(
            token, body.repo, body.branch, bundle_files(job), message, body.pull_request
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except github.GitHubError as error:
        raise _refused(error) from error
    store.record(
        job.project_id, "export.pushed", id=job.status.id, repo=body.repo, branch=body.branch
    )
    return PushResult(**done.__dict__)
