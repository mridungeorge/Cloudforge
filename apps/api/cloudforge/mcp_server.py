"""CloudForge as an MCP server over stdio (brief section 17, FR-22).

It exposes read tools for a project's design, cost, availability and findings, and one tool that
starts generation. Every tool goes through the CloudForge API as a signed-in person, so roles and
row level security apply exactly as in the browser, and generation is the same validated export.

Run it from an MCP client such as Claude Code:

    python -m cloudforge.mcp_server

with CLOUDFORGE_URL (default http://localhost:8000), CLOUDFORGE_EMAIL and CLOUDFORGE_PASSWORD in
its environment. The password stays in the client's configuration on your machine.
"""

import http.cookiejar
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from typing import IO, Any

PROTOCOL = "2025-06-18"
SUPPORTED = {"2025-06-18", "2025-03-26", "2024-11-05"}
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
Api = Callable[[str, str, Any], Any]

_PROJECT = {"type": "string", "description": "The project id, from list_projects."}
_CLOUD = {"type": "string", "enum": ["aws", "azure"], "default": "aws"}
_EXPORT_CLOUD = {"type": "string", "enum": ["aws", "azure", "gcp"], "default": "aws"}
_LENS = {
    "type": "string",
    "enum": ["direct", "aws", "azure", "gcp"],
    "default": "direct",
    "description": "Where the models run: the provider's own API, or a cloud platform.",
}


def _schema(**properties: Any) -> dict[str, Any]:
    required = [k for k, v in properties.items() if "default" not in v]
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_projects",
        "description": "List the CloudForge projects you can open, newest first, with their ids.",
        "inputSchema": _schema(),
    },
    {
        "name": "get_design",
        "description": "Read a project's current design (the architecture IR) and its version.",
        "inputSchema": _schema(project_id=_PROJECT),
    },
    {
        "name": "get_cost",
        "description": "The engine's monthly cost estimate for a project's current design, with "
        "every line and its price source. Google Cloud has no prices yet.",
        "inputSchema": _schema(project_id=_PROJECT, cloud=_CLOUD),
    },
    {
        "name": "get_availability",
        "description": "Composite availability from published SLAs, whether the target is met, "
        "single points of failure and recovery checks for a project's current design.",
        "inputSchema": _schema(project_id=_PROJECT, cloud=_CLOUD),
    },
    {
        "name": "get_findings",
        "description": "The rule engine's review findings (availability, reliability, "
        "confidentiality, identity, cost, operations) for a project's current design.",
        "inputSchema": _schema(project_id=_PROJECT, cloud=_CLOUD),
    },
    {
        "name": "get_ai_design",
        "description": "Read an AI project's current design (the AI IR) and its version. AI "
        "projects show domain 'ai' in list_projects.",
        "inputSchema": _schema(project_id=_PROJECT),
    },
    {
        "name": "get_ai_evaluation",
        "description": "For an AI project's current design on one hosting option: the cost "
        "estimate with price sources, context and latency budgets, availability from published "
        "SLAs, and the review findings. Quality is not predicted; it is measured by the evals.",
        "inputSchema": _schema(project_id=_PROJECT, lens=_LENS),
    },
    {
        "name": "get_ai_learning_path",
        "description": "The lessons of the open curriculum AI Engineering from Scratch behind an "
        "AI project's components and findings, in order, as links.",
        "inputSchema": _schema(project_id=_PROJECT),
    },
    {
        "name": "start_generation",
        "description": "Generate Terraform, Ansible, the lab and the blueprint for the current "
        "design and validate them in the sandbox. Returns a job id; nothing is deployed. Needs "
        "editor access to the project.",
        "inputSchema": _schema(project_id=_PROJECT, cloud=_EXPORT_CLOUD),
    },
    {
        "name": "generation_status",
        "description": "The status and step results of a generation job. A passed job can be "
        "downloaded as a zip from the CloudForge web app.",
        "inputSchema": _schema(job_id={"type": "string", "description": "From start_generation."}),
    },
]
_NAMES = {t["name"] for t in TOOLS}
for _tool in TOOLS:
    _tool["annotations"] = {
        "readOnlyHint": _tool["name"] != "start_generation",
        "openWorldHint": False,
    }


class ToolInputError(ValueError):
    pass


def _id(arguments: dict[str, Any], key: str) -> str:
    value = arguments.get(key)
    if not isinstance(value, str) or not _ID.match(value):
        raise ToolInputError(f"{key} must be an id made of letters, digits, '-' or '_'")
    return value


def _cloud(arguments: dict[str, Any], allowed: Sequence[str]) -> str:
    value = arguments.get("cloud", "aws")
    if value not in allowed:
        raise ToolInputError(f"cloud must be one of {', '.join(allowed)}")
    return str(value)


class Server:
    def __init__(self, api: Api) -> None:
        self.api = api

    def _evaluate(self, arguments: dict[str, Any]) -> dict[str, Any]:
        project = _id(arguments, "project_id")
        cloud = _cloud(arguments, _CLOUD["enum"])
        design = self.api("GET", f"/v1/projects/{project}", None)
        path = f"/v1/engines/evaluate?cloud={cloud}"
        result: dict[str, Any] = self.api("POST", path, design["ir"])
        return result

    def _run(self, name: str, arguments: dict[str, Any]) -> Any:
        if name == "list_projects":
            return self.api("GET", "/v1/projects", None)
        if name == "get_design":
            return self.api("GET", f"/v1/projects/{_id(arguments, 'project_id')}", None)
        if name == "get_cost":
            return self._evaluate(arguments)["cost"] or {"note": "no prices for this cloud"}
        if name == "get_availability":
            return self._evaluate(arguments)["availability"]
        if name == "get_findings":
            return self._evaluate(arguments)["review"]
        if name == "get_ai_design":
            return self.api("GET", f"/v1/ai/projects/{_id(arguments, 'project_id')}", None)
        if name == "get_ai_evaluation":
            project = _id(arguments, "project_id")
            lens = arguments.get("lens", "direct")
            if lens not in _LENS["enum"]:
                raise ToolInputError(f"lens must be one of {', '.join(_LENS['enum'])}")
            design = self.api("GET", f"/v1/ai/projects/{project}", None)
            return self.api("POST", f"/v1/ai/engines/evaluate?lens={lens}", design["ir"])
        if name == "get_ai_learning_path":
            project = _id(arguments, "project_id")
            return self.api("GET", f"/v1/ai/projects/{project}/learning-path", None)
        if name == "start_generation":
            project = _id(arguments, "project_id")
            cloud = _cloud(arguments, _EXPORT_CLOUD["enum"])
            return self.api("POST", f"/v1/projects/{project}/export?cloud={cloud}", None)
        if name == "generation_status":
            return self.api("GET", f"/v1/exports/{_id(arguments, 'job_id')}", None)
        raise AssertionError(name)

    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        method, ident = message.get("method"), message.get("id")
        if ident is None:
            return None  # a notification needs no answer
        params = message.get("params") or {}
        if method == "initialize":
            asked = params.get("protocolVersion")
            return _result(
                ident,
                {
                    "protocolVersion": asked if asked in SUPPORTED else PROTOCOL,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "cloudforge", "version": "1"},
                    "instructions": "Read CloudForge designs and their engine results, and start "
                    "validated generation. Figures come from CloudForge's engines.",
                },
            )
        if method == "ping":
            return _result(ident, {})
        if method == "tools/list":
            return _result(ident, {"tools": TOOLS})
        if method == "tools/call":
            name = params.get("name")
            if name not in _NAMES:
                return _error(ident, -32602, f"unknown tool: {name}")
            arguments = params.get("arguments") or {}
            try:
                found = self._run(str(name), arguments)
                return _content(ident, found, False)
            except ToolInputError as error:
                return _content(ident, {"error": str(error)}, True)
            except ApiError as error:
                return _content(ident, {"error": str(error), "status": error.status}, True)
        return _error(ident, -32601, f"unknown method: {method}")


def _result(ident: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def _error(ident: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}


def _content(ident: Any, value: Any, is_error: bool) -> dict[str, Any]:
    text = json.dumps(value, separators=(",", ":"))
    return _result(ident, {"content": [{"type": "text", "text": text}], "isError": is_error})


def serve(server: Server, source: IO[str], sink: IO[str]) -> None:
    """Newline-delimited JSON-RPC, as the MCP stdio transport specifies."""
    for line in source:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            reply: dict[str, Any] | None = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "parse error"},
            }
        else:
            reply = (
                server.handle(message)
                if isinstance(message, dict)
                else {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "bad"}}
            )
        if reply is not None:
            sink.write(json.dumps(reply) + "\n")
            sink.flush()


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class HttpApi:
    """Signs in once with the person's own account and keeps the session cookie."""

    def __init__(self, url: str, email: str, password: str) -> None:
        if not url.startswith(("http://", "https://")):
            raise SystemExit("CLOUDFORGE_URL must start with http:// or https://")
        self.url = url.rstrip("/")
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self.credentials = {"email": email, "password": password}
        self.signed_in = False

    def _send(self, method: str, path: str, body: Any) -> Any:
        data = None if body is None else json.dumps(body).encode()
        headers = {"content-type": "application/json"} if data else {}
        request = urllib.request.Request(self.url + path, data, headers, method=method)
        try:
            with self.opener.open(request, timeout=60) as response:
                text = response.read().decode()
        except urllib.error.HTTPError as error:
            try:
                detail = json.loads(error.read().decode()).get("detail")
            except (ValueError, AttributeError):
                detail = None
            message = str(detail or f"CloudForge answered {error.code}")
            raise ApiError(error.code, message) from error
        except urllib.error.URLError as error:
            raise ApiError(0, f"CloudForge cannot be reached at {self.url}") from error
        return json.loads(text) if text else None

    def __call__(self, method: str, path: str, body: Any = None) -> Any:
        if not self.signed_in:
            self._send("POST", "/v1/auth/login", self.credentials)
            self.signed_in = True
        try:
            return self._send(method, path, body)
        except ApiError as error:
            if error.status != 401:
                raise
            self.signed_in = False  # the session ended; sign in again once
            self._send("POST", "/v1/auth/login", self.credentials)
            self.signed_in = True
            return self._send(method, path, body)


def main() -> None:
    email, password = os.environ.get("CLOUDFORGE_EMAIL"), os.environ.get("CLOUDFORGE_PASSWORD")
    if not email or not password:
        raise SystemExit("set CLOUDFORGE_EMAIL and CLOUDFORGE_PASSWORD for the MCP server")
    url = os.environ.get("CLOUDFORGE_URL", "http://localhost:8000")
    quoted = urllib.parse.urlsplit(url)
    if quoted.scheme == "http" and quoted.hostname not in ("localhost", "127.0.0.1"):
        raise SystemExit("use https for a CloudForge that is not on this machine")
    serve(Server(HttpApi(url, email, password)), sys.stdin, sys.stdout)


if __name__ == "__main__":
    main()
