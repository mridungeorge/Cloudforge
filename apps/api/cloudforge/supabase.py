"""Supabase Auth and Postgres over their HTTP APIs, with the same interface as the SQLite store.

Reads and writes a person asks for are made with that person's token, so row level security in
the database decides what they may touch. The service key is used only for rows the server
alone writes: assistant messages, model calls and export audit entries.
"""

import base64
import contextlib
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from cloudforge.ai.models import AiIR
from cloudforge.ir.models import ArchitectureIR
from cloudforge.store import (
    AiProjectState,
    Conflict,
    NotFound,
    ProjectState,
    ProjectSummary,
    State,
    VersionInfo,
    _check_version,
    _now,
    in_domain,
)

TIMEOUT = 20

# The signed-in person for this request: (access token, user id).
signed_in: ContextVar[tuple[str, str] | None] = ContextVar("signed_in", default=None)


class SupabaseError(Exception):
    """Supabase could not be reached or answered in a way the app does not expect."""


class Forbidden(Exception):
    pass


class _Refused(Exception):
    def __init__(self, status: int, body: dict[str, Any]) -> None:
        self.status = status
        # Auth names the error in error_code (its code is the HTTP status); PostgREST uses code.
        self.code = str(body.get("error_code") or body.get("code") or body.get("error") or "")
        self.message = str(body.get("message") or body.get("msg") or "request refused")
        super().__init__(f"{status} {self.code}: {self.message}")


@dataclass(frozen=True)
class Session:
    access_token: str
    refresh_token: str
    user_id: str
    email: str


class _Http:
    def __init__(self, url: str) -> None:
        if not url.startswith(("http://", "https://")):
            raise SupabaseError("SUPABASE_URL must start with http:// or https://")
        self.url = url.rstrip("/")

    def send(
        self,
        method: str,
        path: str,
        key: str,
        token: str | None = None,
        body: Any = None,
        parse: Callable[[str], Any] = json.loads,
    ) -> Any:
        headers = {"apikey": key, "authorization": f"Bearer {token or key}"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["content-type"] = "application/json"
        request = urllib.request.Request(self.url + path, data, headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                text = response.read().decode()
        except urllib.error.HTTPError as error:
            try:
                detail = json.loads(error.read().decode())
            except ValueError:
                detail = {}
            if error.code >= 500:
                raise SupabaseError(f"Supabase answered {error.code}") from error
            raise _Refused(error.code, detail) from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise SupabaseError("Supabase cannot be reached") from error
        return parse(text) if text else None


class SupabaseAuth:
    def __init__(self, url: str, anon_key: str) -> None:
        self._http = _Http(url)
        self._anon = anon_key

    def _call(self, method: str, path: str, body: Any = None, token: str | None = None) -> Any:
        return self._http.send(method, f"/auth/v1{path}", self._anon, token, body)

    @staticmethod
    def _session(answer: dict[str, Any]) -> Session:
        user = answer["user"]
        return Session(answer["access_token"], answer["refresh_token"], user["id"], user["email"])

    def sign_up(self, email: str, password: str) -> Session | None:
        """None means the account exists now but its email must be confirmed first."""
        try:
            answer = self._call("POST", "/signup", {"email": email, "password": password})
        except _Refused as error:
            if error.code in ("user_already_exists", "email_exists"):
                raise Conflict("there is already an account with that email") from error
            raise ValueError(error.message) from error
        return self._session(answer) if "access_token" in answer else None

    def log_in(self, email: str, password: str) -> Session | None:
        return self._token("password", {"email": email, "password": password})

    def refresh(self, refresh_token: str) -> Session | None:
        return self._token("refresh_token", {"refresh_token": refresh_token})

    def _token(self, grant: str, body: dict[str, str]) -> Session | None:
        try:
            return self._session(self._call("POST", f"/token?grant_type={grant}", body))
        except _Refused as error:
            if error.status == 429:
                raise SupabaseError("too many sign-in attempts; wait a few minutes") from error
            return None

    def user(self, access_token: str) -> dict[str, Any] | None:
        """Who the token belongs to, its assurance level and their verified TOTP factor."""
        try:
            found = self._call("GET", "/user", token=access_token)
        except _Refused:
            return None
        factors = [f for f in found.get("factors") or [] if f.get("factor_type") == "totp"]
        verified = [f["id"] for f in factors if f.get("status") == "verified"]
        return {
            "id": found["id"],
            "email": found["email"],
            "aal": claims(access_token).get("aal", "aal1"),
            "mfa": bool(verified),
            "factor": verified[0] if verified else None,
            "unverified": [f["id"] for f in factors if f.get("status") != "verified"],
        }

    def sign_out(self, access_token: str, scope: str = "local") -> None:
        with contextlib.suppress(_Refused):  # already signed out or expired
            self._call("POST", f"/logout?scope={scope}", token=access_token)

    def recover(self, email: str, redirect_to: str) -> None:
        """Ask Auth to mail a reset link. Refusals are not reported, so nobody learns whether
        an account exists."""
        query = urllib.parse.urlencode({"redirect_to": redirect_to})
        try:
            self._call("POST", f"/recover?{query}", {"email": email})
        except _Refused as error:
            if error.status == 429:
                raise SupabaseError("too many reset requests; wait a few minutes") from error

    def update_password(self, access_token: str, password: str) -> None:
        try:
            self._call("PUT", "/user", {"password": password}, token=access_token)
        except _Refused as error:
            if error.status == 401:
                raise PermissionError("this reset link has expired") from error
            raise ValueError(error.message) from error

    def enroll(self, access_token: str) -> dict[str, str]:
        found = self._call(
            "POST", "/factors", {"factor_type": "totp", "friendly_name": "CloudForge"}, access_token
        )
        return {
            "factor_id": found["id"],
            "secret": found["totp"]["secret"],
            "uri": found["totp"]["uri"],
        }

    def unenroll(self, access_token: str, factor_id: str) -> None:
        try:
            self._call("DELETE", f"/factors/{urllib.parse.quote(factor_id)}", token=access_token)
        except _Refused as error:
            raise PermissionError(error.message) from error

    def verify(self, access_token: str, factor_id: str, code: str) -> Session | None:
        """Challenge and verify a factor; the new session is at aal2. None for a wrong code."""
        factor = urllib.parse.quote(factor_id)
        try:
            challenge = self._call("POST", f"/factors/{factor}/challenge", {}, access_token)
            answer = self._call(
                "POST",
                f"/factors/{factor}/verify",
                {"challenge_id": challenge["id"], "code": code},
                access_token,
            )
        except _Refused as error:
            if error.status == 429:
                raise SupabaseError("too many attempts; wait a few minutes") from error
            return None
        return self._session(answer)


def claims(token: str) -> dict[str, Any]:
    """A JWT's payload, unverified: call only with a token Auth has just accepted."""
    try:
        payload = token.split(".")[1]
        decoded = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return {}
    return decoded if isinstance(decoded, dict) else {}


def _translate(error: _Refused) -> Exception:
    if error.code in ("CF404", "22P02"):  # 22P02: not a uuid, so nothing by that id
        return NotFound(error.message)
    if error.code in ("CF409", "P0001", "23505"):
        return Conflict(error.message)
    if error.code == "42501":
        return Forbidden(error.message)
    return SupabaseError(str(error))


# NFR-12: every use of the service key is logged, without values, for the audit log review.
service_log = logging.getLogger("cloudforge.service_key")


def _log_service_use(method: str, path: str) -> None:
    service_log.info("service key used: %s %s", method, path.split("?", 1)[0])


class SupabaseStore:
    def __init__(self, url: str, anon_key: str, service_key: str) -> None:
        self._http = _Http(url)
        self._anon = anon_key
        self._service = service_key
        self.auth = SupabaseAuth(url, anon_key)

    # -- transport

    def _send(
        self,
        method: str,
        path: str,
        body: Any = None,
        service: bool = False,
        parse: Callable[[str], Any] = json.loads,
    ) -> Any:
        if service:
            key, token = self._service, None
            _log_service_use(method, f"/rest/v1{path}")
        else:
            session = signed_in.get()
            if session is None:
                raise SupabaseError("nobody is signed in for this request")
            key, token = self._anon, session[0]
        try:
            return self._http.send(method, f"/rest/v1{path}", key, token, body, parse)
        except _Refused as error:
            raise _translate(error) from error

    def _rpc(self, function: str, **arguments: Any) -> Any:
        return self._send("POST", f"/rpc/{function}", arguments)

    def _select(self, table: str, parse: Callable[[str], Any] = json.loads, **query: str) -> Any:
        encoded = urllib.parse.urlencode(query)
        return self._send("GET", f"/{table}?{encoded}", parse=parse)

    def _require_project(self, project_id: str) -> None:
        if not self._select("projects", select="id", id=f"eq.{project_id}"):
            raise NotFound(project_id)

    # -- projects and versions

    def create(self, name: str, ir: ArchitectureIR, owner: str | None = None) -> ProjectState:
        # The database makes the signed-in person the owner; `owner` is for the SQLite store.
        return self._create(name, ir, ProjectState)

    def ai_create(self, name: str, ir: AiIR, owner: str | None = None) -> AiProjectState:
        return self._create(name, ir, AiProjectState)

    def _create(self, name: str, ir: BaseModel, kind: type[State]) -> State:
        project_id = self._rpc("create_project", p_name=name, p_document=ir.model_dump(mode="json"))
        return self._get(project_id, kind)

    def list_projects(self, user_id: str) -> list[ProjectSummary]:
        rows = self._select("projects", select="id,name,created_at", order="created_at.desc")
        # A project's domain never changes, so its first version says which it is.
        first = self._select(
            "ir_versions", select="project_id,domain:document->>domain", version="eq.1"
        )
        domains = {row["project_id"]: row["domain"] or "cloud" for row in first}
        return [ProjectSummary(**row, domain=domains.get(row["id"], "cloud")) for row in rows]

    def get(self, project_id: str) -> ProjectState:
        return self._get(project_id, ProjectState)

    def ai_get(self, project_id: str) -> AiProjectState:
        return self._get(project_id, AiProjectState)

    def _get(self, project_id: str, kind: type[State]) -> State:
        state = self._rpc("project_state", p_project=project_id)
        if state is None:
            raise NotFound(project_id)
        in_domain(project_id, state["ir"], kind)
        return kind.model_validate(state)

    def _same_domain(self, project_id: str, kind: type[BaseModel]) -> None:
        """The other domain's routes cannot change a project. A project the caller cannot see is
        left for the database to refuse, so row level security is what keeps strangers out."""
        state = self._rpc("project_state", p_project=project_id)
        if state is not None:
            in_domain(project_id, state["ir"], kind)

    def versions(self, project_id: str) -> list[VersionInfo]:
        rows = self._select(
            "ir_versions",
            select="version,parent,created_at",
            project_id=f"eq.{project_id}",
            order="version",
        )
        if not rows:
            raise NotFound(project_id)
        return [VersionInfo(**row) for row in rows]

    def version_ir(self, project_id: str, version: int) -> ArchitectureIR:
        return ArchitectureIR.model_validate(self._document(project_id, version))

    def ai_version_ir(self, project_id: str, version: int) -> AiIR:
        return AiIR.model_validate(self._document(project_id, version))

    def _document(self, project_id: str, version: int) -> dict[str, Any]:
        _check_version(project_id, version)
        rows = self._select(
            "ir_versions", select="document", project_id=f"eq.{project_id}", version=f"eq.{version}"
        )
        if not rows:
            raise NotFound(f"{project_id} version {version}")
        document: dict[str, Any] = rows[0]["document"]
        return document

    def append(self, project_id: str, base_version: int, ir: ArchitectureIR) -> ProjectState:
        return self._append(project_id, base_version, ir, ProjectState)

    def ai_append(self, project_id: str, base_version: int, ir: AiIR) -> AiProjectState:
        return self._append(project_id, base_version, ir, AiProjectState)

    def _append(
        self, project_id: str, base_version: int, ir: BaseModel, kind: type[State]
    ) -> State:
        self._same_domain(project_id, kind)
        self._rpc(
            "append_version",
            p_project=project_id,
            p_base=base_version,
            p_document=ir.model_dump(mode="json"),
        )
        return self._get(project_id, kind)

    def undo(self, project_id: str) -> ProjectState:
        return self._move("undo_version", project_id, ProjectState)

    def redo(self, project_id: str) -> ProjectState:
        return self._move("redo_version", project_id, ProjectState)

    def ai_undo(self, project_id: str) -> AiProjectState:
        return self._move("undo_version", project_id, AiProjectState)

    def ai_redo(self, project_id: str) -> AiProjectState:
        return self._move("redo_version", project_id, AiProjectState)

    def _move(self, function: str, project_id: str, kind: type[State]) -> State:
        self._same_domain(project_id, kind)
        self._rpc(function, p_project=project_id)
        return self._get(project_id, kind)

    def set_layout(self, project_id: str, version: int, layout: dict[str, Any]) -> None:
        _check_version(project_id, version)
        self._rpc("set_layout", p_project=project_id, p_version=version, p_positions=layout)

    # -- members

    def role(self, project_id: str, user_id: str) -> str | None:
        try:
            rows = self._select(
                "project_members",
                select="role",
                project_id=f"eq.{project_id}",
                user_id=f"eq.{user_id}",
            )
        except NotFound:
            return None
        return str(rows[0]["role"]) if rows else None

    def find_user(self, project_id: str, email: str) -> str | None:
        found = self._rpc("find_user", p_project=project_id, p_email=email)
        return None if found is None else str(found)

    def members(self, project_id: str) -> list[dict[str, Any]]:
        return list(self._rpc("member_list", p_project=project_id))

    def delete_project(self, project_id: str) -> None:
        # Row level security lets only an owner delete; the cascade removes its history.
        self._send("DELETE", f"/projects?id=eq.{urllib.parse.quote(project_id)}")

    def purge(self, chat_before: str, calls_before: str) -> dict[str, int]:
        """Retention across every project, so it runs with the service key (a scheduled job)."""
        counts = {}
        for table, cutoff in (("chat_messages", chat_before), ("llm_calls", calls_before)):
            query = urllib.parse.urlencode({"created_at": f"lt.{cutoff}", "select": "id"})
            removed = self._send("DELETE", f"/{table}?{query}", None, service=True)
            counts[table] = len(removed) if isinstance(removed, list) else 0
        return counts

    def delete_user(self, user_id: str) -> None:
        """Remove the account through the Auth admin API; memberships cascade in the database."""
        path = f"/auth/v1/admin/users/{urllib.parse.quote(user_id)}"
        _log_service_use("DELETE", path)
        try:
            self._http.send("DELETE", path, self._service)
        except _Refused as error:
            raise _translate(error) from error

    def set_member(self, project_id: str, user_id: str, role: str | None) -> None:
        self._rpc("set_member", p_project=project_id, p_user=user_id, p_role=role)

    # -- audit log

    def record(self, project_id: str, action: str, **detail: Any) -> None:
        session = signed_in.get()
        row = {
            "project_id": project_id,
            "actor": session[1] if session else None,
            "action": action,
            "detail": detail,
        }
        self._send("POST", "/audit_log", row, service=True)

    def audit_log(self, project_id: str) -> list[dict[str, Any]]:
        return list(self._rpc("project_audit", p_project=project_id))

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
        session = signed_in.get()
        content = {
            "text": text,
            "trace_id": trace_id,
            "version_before": version_before,
            "version_after": version_after,
        }
        row = {
            "project_id": project_id,
            "author": author,
            "content": content,
            "created_by": session[1] if session else None,
        }
        self._send("POST", "/chat_messages", row, service=True)

    # -- lab results pasted back as blueprint evidence

    def add_lab_results(self, project_id: str, version: int, results: list[dict[str, Any]]) -> None:
        self._require_project(project_id)
        row = {"project_id": project_id, "version": version, "results": results}
        self._send("POST", "/lab_evidence", row, service=True)

    def lab_results(self, project_id: str) -> list[dict[str, Any]]:
        self._require_project(project_id)
        return list(
            self._select(
                "lab_evidence",
                select="version,results,created_at",
                project_id=f"eq.{project_id}",
                order="seq",
            )
        )

    def clear_lab_results(self, project_id: str) -> None:
        self._require_project(project_id)
        query = urllib.parse.urlencode({"project_id": f"eq.{project_id}"})
        self._send("DELETE", f"/lab_evidence?{query}", None, service=True)

    # -- comments on a design

    def add_comment(self, project_id: str, node_id: str | None, text: str) -> None:
        self._require_project(project_id)
        session = signed_in.get()
        row = {
            "project_id": project_id,
            "node_id": node_id,
            "author": session[1] if session else None,
            "text": text,
        }
        self._send("POST", "/comments", row, service=True)

    def comments(self, project_id: str) -> list[dict[str, Any]]:
        self._require_project(project_id)
        emails = {m["user_id"]: m["email"] for m in self.members(project_id)}
        rows = self._select(
            "comments",
            select="id,node_id,author,text,resolved,created_at",
            project_id=f"eq.{project_id}",
            order="seq",
        )
        return [r | {"author": emails.get(r["author"])} for r in rows]

    def resolve_comment(self, project_id: str, comment_id: str, resolved: bool) -> None:
        if comment_id not in {c["id"] for c in self.comments(project_id)}:
            raise NotFound(comment_id)
        query = urllib.parse.urlencode({"id": f"eq.{comment_id}", "project_id": f"eq.{project_id}"})
        self._send("PATCH", f"/comments?{query}", {"resolved": resolved}, service=True)

    def messages(self, project_id: str) -> list[dict[str, Any]]:
        self._require_project(project_id)
        rows = self._select(
            "chat_messages",
            select="author,content,created_at",
            project_id=f"eq.{project_id}",
            order="seq",
        )
        return [
            {
                "author": r["author"],
                "text": r["content"]["text"],
                "version_before": r["content"]["version_before"],
                "version_after": r["content"]["version_after"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def add_llm_call(self, project_id: str, call: dict[str, Any]) -> None:
        session = signed_in.get()
        row = call | {"project_id": project_id, "user_id": session[1] if session else None}
        if "cost_usd" in row:
            row["cost_usd"] = str(row["cost_usd"])  # a string keeps the exact decimal
        row.setdefault("created_at", _now())
        self._send("POST", "/llm_calls", row, service=True)

    def llm_calls(self, project_id: str) -> list[dict[str, Any]]:
        rows = self._select(
            "llm_calls",
            parse=lambda text: json.loads(text, parse_float=Decimal),
            select="*",
            project_id=f"eq.{project_id}",
            order="created_at",
        )
        return [row | {"cost_usd": str(row["cost_usd"])} for row in rows]

    def calls_since(self, since: str) -> list[dict[str, Any]]:
        # Across projects, so it reads with the service key; only operators reach it.
        query = urllib.parse.urlencode(
            {"select": "*", "created_at": f"gte.{since}", "order": "created_at"}
        )
        rows = self._send(
            "GET",
            f"/llm_calls?{query}",
            parse=lambda text: json.loads(text, parse_float=Decimal),
            service=True,
        )
        return [row | {"cost_usd": str(row["cost_usd"])} for row in rows]

    def month_spend(self, project_id: str) -> Decimal:
        return Decimal(self._rpc("month_spend", p_project=project_id))
