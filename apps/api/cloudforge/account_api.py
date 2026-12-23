"""Password reset and MFA (brief section 12: "Supabase Auth with MFA available").

With Supabase, Supabase Auth mails reset links and runs TOTP factors; the API passes the user's
own token through. With the SQLite store the same routes use local tables: a reset link holds a
random token whose hash is stored for an hour, and TOTP follows RFC 6238 with replay protection.
"""

import logging
import os
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from cloudforge import mail, ratelimit, totp
from cloudforge.auth import (
    MIN_PASSWORD,
    CurrentIdentity,
    PendingUser,
    User,
    _token_hash,
    hash_password,
    normal_email,
    renew_session,
    set_session_cookies,
)
from cloudforge.projects_store import StoreDep
from cloudforge.store import Store
from cloudforge.supabase import SupabaseStore

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/auth")
RESET_HOURS = 1


def web_url() -> str:
    return os.environ.get("CLOUDFORGE_WEB_URL", "http://127.0.0.1:3000").rstrip("/")


class Recover(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def normal(cls, value: str) -> str:
        return normal_email(value)


class Reset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=10, max_length=4000)
    password: str = Field(max_length=200)
    # The authenticator code, needed with Supabase when the account has MFA: a link token, or a
    # password-only session, is aal1.
    code: str | None = Field(default=None, max_length=10)


def _send_quietly(to: str, subject: str, body: str) -> None:
    try:
        mail.send(to, subject, body)
    except Exception:  # a mail server failure is logged, never shown to the person asking
        log.exception("the password reset mail could not be sent")


@router.post("/recover", status_code=202)
def recover(
    body: Recover, request: Request, store: StoreDep, background: BackgroundTasks
) -> Response:
    """Mail a reset link. The answer is the same whether or not the account exists: the mail
    is sent after the answer, so neither its time nor a mail server failure shows."""
    email = body.email
    ratelimit.check("auth", f"recover:{ratelimit.address(request)}:{email}")
    ratelimit.check("auth", f"recover-to:{email}")  # one inbox, whatever the address
    ratelimit.check("auth", f"recover-from:{ratelimit.address(request)}")  # X-f75d2eead0
    if isinstance(store, SupabaseStore):
        store.auth.recover(email, f"{web_url()}/reset")
    elif found := store.user_by_email(email):
        token = secrets.token_urlsafe(32)
        expires = datetime.now(UTC) + timedelta(hours=RESET_HOURS)
        store.add_reset(_token_hash(token), found["id"], expires.isoformat())
        background.add_task(
            _send_quietly,
            email,
            "Reset your CloudForge password",
            f"Someone asked to reset the password for this account. If it was you, open\n\n"
            f"{web_url()}/reset#token={token}\n\nwithin {RESET_HOURS} hour. "
            "If it was not, ignore this message; nothing has changed.",
        )
    return Response(status_code=202)


@router.post("/reset", status_code=204)
def reset(body: Reset, request: Request, store: StoreDep) -> Response:
    ratelimit.check("auth", f"reset:{ratelimit.address(request)}")
    if len(body.password) < MIN_PASSWORD:
        raise HTTPException(422, f"use at least {MIN_PASSWORD} characters for the password")
    expired = HTTPException(400, "this reset link has expired or was already used")
    if isinstance(store, SupabaseStore):
        token = _second_factor(request, store, body.token, body.code, expired)
        try:
            store.auth.update_password(token, body.password)
        except PermissionError as error:
            raise expired from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        store.auth.sign_out(token, scope="global")  # every session ends with a reset
    else:
        user_id = store.take_reset(_token_hash(body.token))
        if user_id is None:
            raise expired
        store.reset_password(user_id, hash_password(body.password))  # X-025a9417f5
    return Response(status_code=204)


def _second_factor(
    request: Request, store: SupabaseStore, token: str, code: str | None, expired: Exception
) -> str:
    """The token to change the password with: at aal2 when the account has MFA."""
    found = store.auth.user(token)
    if found is None:
        raise expired
    if not found["mfa"] or found["aal"] == "aal2":
        return token
    ratelimit.check("auth", _mfa_key(request, found["id"]))
    session = store.auth.verify(token, found["factor"] or "", code) if code else None
    if session is None:
        raise HTTPException(
            401,
            "enter the code from your authenticator app",
            headers={"x-cloudforge-mfa": "required"},
        )
    return session.access_token


def _mfa_key(request: Request, user_id: str) -> str:
    # X-8e7b2b9663: per address as well, so guesses from elsewhere cannot lock the owner out.
    return f"mfa:{ratelimit.address(request)}:{user_id}"


class MfaStatus(BaseModel):
    enabled: bool


class Enrolment(BaseModel):
    factor_id: str
    secret: str
    uri: str


class Code(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(max_length=10)


class Confirm(Code):
    factor_id: str = Field(max_length=100)


@router.get("/mfa")
def mfa_status(who: CurrentIdentity) -> MfaStatus:
    return MfaStatus(enabled=who.mfa)


@router.post("/mfa/enroll")
def mfa_enroll(who: CurrentIdentity, store: StoreDep) -> Enrolment:
    if who.mfa:
        raise HTTPException(409, "MFA is already on; switch it off first to use a new app")
    if isinstance(store, SupabaseStore):
        for stale in who.unverified:  # an enrolment that was never confirmed
            store.auth.unenroll(who.token, stale)
        return Enrolment(**store.auth.enroll(who.token))
    secret = totp.new_secret()
    store.set_mfa(who.id, secret)
    return Enrolment(factor_id="totp", secret=secret, uri=totp.uri(secret, who.email))


def _check_local_code(store: Store, user_id: str, code: str) -> bool:
    factor = store.mfa_factor(user_id)
    step = totp.verify(factor["secret"], code) if factor else None
    return step is not None and store.use_mfa_step(user_id, step)


@router.post("/mfa/confirm", status_code=204)
def mfa_confirm(
    body: Confirm, request: Request, response: Response, who: CurrentIdentity, store: StoreDep
) -> Response:
    """Finish enrolment with a first code; this session counts as having passed MFA."""
    ratelimit.check("auth", _mfa_key(request, who.id))
    wrong = HTTPException(422, "that code is not right; check the time on your device")
    if isinstance(store, SupabaseStore):
        session = store.auth.verify(who.token, body.factor_id, body.code)
        if session is None:
            raise wrong
        set_session_cookies(response, request, session)
    else:
        if not _check_local_code(store, who.id, body.code):
            raise wrong
        # X-81e9a0ee3a: a new token once MFA is passed, not the one from before it.
        if not renew_session(response, request, store, who.token, "aal2"):
            raise HTTPException(401, "sign in to continue")
    response.status_code = 204
    return response


@router.post("/mfa/verify")
def mfa_verify(
    body: Code, request: Request, response: Response, who: PendingUser, store: StoreDep
) -> User:
    """The second step of signing in."""
    ratelimit.check("auth", _mfa_key(request, who.id))
    wrong = HTTPException(401, "that code is not right, or was already used")
    if not who.mfa:
        raise HTTPException(409, "this account has no MFA")
    if isinstance(store, SupabaseStore):
        session = store.auth.verify(who.token, who.factor or "", body.code)
        if session is None:
            raise wrong
        set_session_cookies(response, request, session)
    else:
        if not _check_local_code(store, who.id, body.code):
            raise wrong
        # X-81e9a0ee3a: a new token once MFA is passed, not the one from before it.
        if not renew_session(response, request, store, who.token, "aal2"):
            raise HTTPException(401, "sign in to continue")
    return User(id=who.id, email=who.email)


@router.delete("/mfa", status_code=204)
def mfa_off(body: Code, request: Request, who: CurrentIdentity, store: StoreDep) -> Response:
    """Switch MFA off; needs a fresh code as well as a session that passed MFA."""
    ratelimit.check("auth", _mfa_key(request, who.id))
    if not who.mfa:
        return Response(status_code=204)
    if isinstance(store, SupabaseStore):
        session = store.auth.verify(who.token, who.factor or "", body.code)
        if session is None:
            raise HTTPException(422, "that code is not right")
        store.auth.unenroll(session.access_token, who.factor or "")
    else:
        if not _check_local_code(store, who.id, body.code):
            raise HTTPException(422, "that code is not right")
        store.delete_mfa(who.id)
    return Response(status_code=204)
