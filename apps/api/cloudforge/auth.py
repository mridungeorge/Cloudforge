"""Sign-in and project roles.

With Supabase configured, Supabase Auth holds the accounts and its tokens live in HTTP-only,
same-site cookies. Without it, local accounts are used: passwords are hashed with scrypt, a
session is a random token in such a cookie and only its hash is stored. A project someone cannot
see is reported as not found.
"""

import hashlib
import hmac
import os
import re
import secrets
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, field_validator

from cloudforge import mail, ratelimit
from cloudforge.projects_store import StoreDep
from cloudforge.store import Conflict, Store, actor
from cloudforge.supabase import Session, SupabaseStore, signed_in

COOKIE = "cf_session"
REFRESH_COOKIE = "cf_refresh"
GITHUB_COOKIE = "cf_github"  # github_api.TOKEN_COOKIE; ends with the CloudForge session
SESSION_DAYS = 7
MIN_PASSWORD = 12
SCRYPT = {"n": 2**14, "r": 8, "p": 1}
Role = Literal["viewer", "editor", "owner"]
RANK = {"viewer": 0, "editor": 1, "owner": 2}

router = APIRouter(prefix="/v1/auth")


class User(BaseModel):
    id: str
    email: str


class LoginResult(User):
    # True when the account has MFA: the session works only after POST /v1/auth/mfa/verify.
    mfa_required: bool = False


class Identity(BaseModel):
    """Who a session belongs to, before the second-factor check."""

    id: str
    email: str
    aal: str = "aal1"
    mfa: bool = False
    factor: str | None = None  # Supabase's verified factor id
    unverified: list[str] = []
    token: str = ""  # Supabase access token, or the local session token

    @property
    def complete(self) -> bool:
        return not self.mfa or self.aal == "aal2"


# No control characters: Postgres drops NUL, so "a@b.co\x00" would reach a@b.co's account under
# a rate-limit key of its own.
_PART = r"[^@\s\x00-\x1f\x7f]+"
EMAIL = re.compile(rf"{_PART}@{_PART}\.{_PART}")


def normal_email(value: str) -> str:
    value = value.strip().lower()
    if not EMAIL.fullmatch(value):
        raise ValueError("enter an email address")
    return value


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)

    @field_validator("email")
    @classmethod
    def normal(cls, value: str) -> str:
        return normal_email(value)


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)
    return f"{salt.hex()}${digest.hex()}"


def password_matches(password: str, stored: str) -> bool:
    salt, _ = stored.split("$")
    return hmac.compare_digest(hash_password(password, bytes.fromhex(salt)), stored)


# Checked when the account does not exist, so both failures take the same time.
_NOBODY = hash_password("no such account")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def secure_cookies(request: Request) -> bool:
    return request.url.scheme == "https" or os.environ.get("CLOUDFORGE_SECURE_COOKIES") == "1"


def _set_cookie(response: Response, request: Request, name: str, value: str) -> None:
    secure = secure_cookies(request)
    response.set_cookie(
        name,
        value,
        max_age=SESSION_DAYS * 86400,
        httponly=True,
        samesite="strict",
        secure=secure,
        path="/",
    )


def _expiry() -> str:
    return (datetime.now(UTC) + timedelta(days=SESSION_DAYS)).isoformat()


def _start_session(
    response: Response,
    request: Request,
    store: Store,
    user_id: str,
    password_hash: str,
    aal: str = "aal1",
) -> bool:
    """False, with no session, if the password checked is no longer the account's
    (X-56eddedf7c)."""
    token = secrets.token_urlsafe(32)
    if not store.add_session(_token_hash(token), user_id, _expiry(), aal, password_hash):
        return False
    _set_cookie(response, request, COOKIE, token)
    return True


def renew_session(
    response: Response, request: Request, store: Store, old_token: str, aal: str
) -> bool:
    """Replace a session with a new token, as when it passes MFA (X-81e9a0ee3a)."""
    token = secrets.token_urlsafe(32)
    if not store.rotate_session(_token_hash(old_token), _token_hash(token), _expiry(), aal):
        return False
    _set_cookie(response, request, COOKIE, token)
    return True


def set_session_cookies(response: Response, request: Request, session: Session) -> None:
    _set_cookie(response, request, COOKIE, session.access_token)
    _set_cookie(response, request, REFRESH_COOKIE, session.refresh_token)


def _supabase_user(request: Request, store: SupabaseStore) -> Identity | None:
    """Who the session belongs to, renewing an expired access token."""
    if (token := request.cookies.get(COOKIE)) and (found := store.auth.user(token)):
        return Identity(**found, token=token)
    refresh = request.cookies.get(REFRESH_COOKIE)
    if refresh:
        # X-5a7ad4a0ce: each refresh spends this API's shared Supabase Auth quota.
        ratelimit.check("auth", f"refresh:{ratelimit.address(request)}")
    if refresh and (session := store.auth.refresh(refresh)):
        request.state.renewed = session  # main.py sends the new cookies
        if found := store.auth.user(session.access_token):
            return Identity(**found, token=session.access_token)
    return None


async def _identify(request: Request, store: StoreDep) -> Identity:
    found: Identity | None = None
    if isinstance(store, SupabaseStore):
        found = await run_in_threadpool(_supabase_user, request, store)
        if found:
            signed_in.set((found.token, found.id))
    elif (cookie := request.cookies.get(COOKIE)) and (
        row := store.session_user(_token_hash(cookie))
    ):
        found = Identity(**row, token=cookie)
    if found is None:
        raise HTTPException(401, "sign in to continue")
    actor.set(found.id)  # X-ffab5de08f: the audit log keeps the id, not the email
    return found


async def pending_user(request: Request, store: StoreDep) -> Identity:
    """A signed-in session that may still owe its second factor: only for MFA verify."""
    return await _identify(request, store)


async def current_identity(request: Request, store: StoreDep) -> Identity:
    found = await _identify(request, store)
    if not found.complete:
        raise HTTPException(
            401,
            "enter the code from your authenticator app",
            headers={"x-cloudforge-mfa": "required"},
        )
    return found


async def current_user(request: Request, store: StoreDep) -> User:
    # Async so the actor set here is seen by the request handler that follows.
    found = await current_identity(request, store)
    return User(id=found.id, email=found.email)


CurrentUser = Annotated[User, Depends(current_user)]
CurrentIdentity = Annotated[Identity, Depends(current_identity)]
PendingUser = Annotated[Identity, Depends(pending_user)]


def check_role(store: StoreDep, project_id: str, user: User, needed: Role) -> None:
    role = store.role(project_id, user.id)
    if role is None:
        raise HTTPException(404, f"not found: {project_id}")
    if RANK[role] < RANK[needed]:
        raise HTTPException(403, f"this needs the {needed} role; you are a {role}")


def require(needed: Role) -> Callable[..., Awaitable[None]]:
    async def dependency(project_id: str, user: CurrentUser, store: StoreDep) -> None:
        check_role(store, project_id, user, needed)

    return dependency


def charge(group: str, cost: int = 1) -> Any:
    """A route dependency that counts the call against the signed-in person's hourly limit."""

    def dependency(user: CurrentUser) -> None:
        ratelimit.check(group, user.id, cost)

    return Depends(dependency)


VIEWER = [Depends(require("viewer"))]
EDITOR = [Depends(require("editor"))]
OWNER = [Depends(require("owner"))]


class SignInOptions(BaseModel):
    invite_only: bool
    password_reset: bool


@router.get("/options")
def options(store: StoreDep) -> SignInOptions:
    """What the sign-in page should offer a signed-out visitor. Public: it holds no names."""
    return SignInOptions(
        invite_only=os.environ.get("CLOUDFORGE_INVITE_ONLY") == "1",
        password_reset=isinstance(store, SupabaseStore) or mail.configured(),
    )


def _may_sign_up(email: str) -> bool:
    if os.environ.get("CLOUDFORGE_INVITE_ONLY") != "1":
        return True
    invited = os.environ.get("CLOUDFORGE_INVITED", "").split(",")
    return email.strip().lower() in {e.strip().lower() for e in invited if e.strip()}


@router.post("/signup", status_code=201)
def sign_up(body: Credentials, request: Request, response: Response, store: StoreDep) -> User:
    ratelimit.check("auth", f"signup:{ratelimit.address(request)}")
    if not _may_sign_up(body.email):
        raise HTTPException(403, "sign-up is by invitation; ask the owner of this site")
    if len(body.password) < MIN_PASSWORD:
        raise HTTPException(422, f"use at least {MIN_PASSWORD} characters for the password")
    try:
        if isinstance(store, SupabaseStore):
            session = store.auth.sign_up(body.email, body.password)
            if session is None:
                raise HTTPException(403, "check your email to confirm the account, then sign in")
            set_session_cookies(response, request, session)
            return User(id=session.user_id, email=session.email)
        password_hash = hash_password(body.password)
        user_id = store.add_user(body.email, password_hash)
    except Conflict as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:  # Supabase's own password and email rules
        raise HTTPException(422, str(error)) from error
    if not _start_session(response, request, store, user_id, password_hash):
        raise HTTPException(401, "sign in to continue")
    return User(id=user_id, email=body.email)


@router.post("/login")
def log_in(body: Credentials, request: Request, response: Response, store: StoreDep) -> LoginResult:
    ratelimit.check("auth", f"login:{ratelimit.address(request)}:{body.email}")
    ratelimit.check("auth", f"login-account:{body.email}")  # guesses spread over addresses
    ratelimit.check("auth", f"login-from:{ratelimit.address(request)}")  # X-f75d2eead0
    refused = HTTPException(401, "that email and password do not match")
    if isinstance(store, SupabaseStore):
        session = store.auth.log_in(body.email, body.password)
        if session is None:
            raise refused
        set_session_cookies(response, request, session)
        found = store.auth.user(session.access_token) or {}
        needs = bool(found.get("mfa")) and found.get("aal") != "aal2"
        return LoginResult(id=session.user_id, email=session.email, mfa_required=needs)
    user = store.user_by_email(body.email)
    stored = user["password_hash"] if user else _NOBODY
    if not password_matches(body.password, stored) or user is None:
        raise refused
    factor = store.mfa_factor(user["id"])
    if not _start_session(response, request, store, user["id"], stored):
        raise refused
    return LoginResult(
        id=user["id"], email=body.email, mfa_required=bool(factor and factor["verified"])
    )


@router.post("/logout", status_code=204)
def log_out(request: Request, store: StoreDep) -> Response:
    token = request.cookies.get(COOKIE)
    if isinstance(store, SupabaseStore):
        # An expired access token cannot end the session, so trade the refresh token for a
        # fresh one first; otherwise the refresh token would stay usable.
        # Over the per-address refresh limit, skip the trade but still clear the cookies
        # (security audit X-5a7ad4a0ce).
        refresh = request.cookies.get(REFRESH_COOKIE)
        fresh = None
        if refresh:
            try:
                ratelimit.check("auth", f"refresh:{ratelimit.address(request)}")
                fresh = store.auth.refresh(refresh)
            except HTTPException:
                pass
        if fresh or token:
            store.auth.sign_out(fresh.access_token if fresh else token or "")
    elif token:
        store.end_session(_token_hash(token))
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path="/")
    response.delete_cookie(GITHUB_COOKIE, path="/")
    return response


@router.get("/me")
def me(user: CurrentUser) -> User:
    return user
