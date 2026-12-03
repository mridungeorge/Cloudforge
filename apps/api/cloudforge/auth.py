"""Local accounts, sessions and project roles. Interim stand-in for Supabase Auth.

Passwords are hashed with scrypt. A session is a random token in an HTTP-only, same-site
cookie; only its hash is stored. A project someone cannot see is reported as not found.
"""

import hashlib
import hmac
import os
import re
import secrets
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from cloudforge import ratelimit
from cloudforge.projects_store import StoreDep
from cloudforge.store import Conflict, actor

COOKIE = "cf_session"
SESSION_DAYS = 7
MIN_PASSWORD = 12
SCRYPT = {"n": 2**14, "r": 8, "p": 1}
Role = Literal["viewer", "editor", "owner"]
RANK = {"viewer": 0, "editor": 1, "owner": 2}

router = APIRouter(prefix="/v1/auth")


class User(BaseModel):
    id: str
    email: str


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)

    @field_validator("email")
    @classmethod
    def normal(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("enter an email address")
        return value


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


def _start_session(response: Response, request: Request, store: StoreDep, user_id: str) -> None:
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(days=SESSION_DAYS)
    store.add_session(_token_hash(token), user_id, expires.isoformat())
    secure = request.url.scheme == "https" or os.environ.get("CLOUDFORGE_SECURE_COOKIES") == "1"
    response.set_cookie(
        COOKIE,
        token,
        max_age=SESSION_DAYS * 86400,
        httponly=True,
        samesite="strict",
        secure=secure,
        path="/",
    )


async def current_user(request: Request, store: StoreDep) -> User:
    # Async so the actor set here is seen by the request handler that follows.
    token = request.cookies.get(COOKIE)
    found = store.session_user(_token_hash(token)) if token else None
    if found is None:
        raise HTTPException(401, "sign in to continue")
    actor.set(found["email"])
    return User(**found)


CurrentUser = Annotated[User, Depends(current_user)]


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


VIEWER = [Depends(require("viewer"))]
EDITOR = [Depends(require("editor"))]
OWNER = [Depends(require("owner"))]


@router.post("/signup", status_code=201)
def sign_up(body: Credentials, request: Request, response: Response, store: StoreDep) -> User:
    ratelimit.check("auth", f"signup:{ratelimit.address(request)}")
    if len(body.password) < MIN_PASSWORD:
        raise HTTPException(422, f"use at least {MIN_PASSWORD} characters for the password")
    try:
        user_id = store.add_user(body.email, hash_password(body.password))
    except Conflict as error:
        raise HTTPException(409, str(error)) from error
    _start_session(response, request, store, user_id)
    return User(id=user_id, email=body.email)


@router.post("/login")
def log_in(body: Credentials, request: Request, response: Response, store: StoreDep) -> User:
    ratelimit.check("auth", f"login:{ratelimit.address(request)}:{body.email}")
    found = store.user_by_email(body.email)
    stored = found["password_hash"] if found else _NOBODY
    if not password_matches(body.password, stored) or found is None:
        raise HTTPException(401, "that email and password do not match")
    _start_session(response, request, store, found["id"])
    return User(id=found["id"], email=body.email)


@router.post("/logout", status_code=204)
def log_out(request: Request, store: StoreDep) -> Response:
    if token := request.cookies.get(COOKIE):
        store.end_session(_token_hash(token))
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/")
    return response


@router.get("/me")
def me(user: CurrentUser) -> User:
    return user
