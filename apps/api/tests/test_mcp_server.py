"""CloudForge as an MCP server (brief section 17). Covers FR-22."""

import io
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from cloudforge.main import app
from cloudforge.mcp_server import PROTOCOL, ApiError, Server, serve
from cloudforge.projects import get_store
from cloudforge.store import Store
from fastapi.testclient import TestClient

GOLDEN = Path(__file__).parent / "golden"


class FakeApi:
    """Answers like the CloudForge API, and records what was asked."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []

    def __call__(self, method: str, path: str, body: Any = None) -> Any:
        self.calls.append((method, path, body))
        if path == "/v1/projects":
            return [{"id": "p1", "name": "Shop", "created_at": "2026-12-01"}]
        if path == "/v1/projects/p1":
            return {"id": "p1", "version": 3, "ir": {"nodes": [{"id": "db"}], "edges": []}}
        if path.startswith("/v1/engines/evaluate"):
            return {
                "cost": {"totals": {"on_demand": "812.40"}, "lines": [], "complete": True},
                "availability": {"composite_pct": "99.95", "meets_target": True, "paths": []},
                "review": {"high": 0, "medium": 1, "low": 0, "findings": [{"rule_id": "r1"}]},
            }
        if path.startswith("/v1/projects/p1/export"):
            return {"id": "job1", "status": "running", "version": 3}
        if path == "/v1/exports/job1":
            return {"id": "job1", "status": "passed", "steps": []}
        raise LookupError(path)


def call(server: Server, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
    assert reply is not None
    return reply


def tool(server: Server, name: str, **arguments: Any) -> tuple[Any, bool]:
    result = call(server, "tools/call", {"name": name, "arguments": arguments})["result"]
    return json.loads(result["content"][0]["text"]), result["isError"]


def test_initialize_and_list_tools() -> None:
    server = Server(FakeApi())
    found = call(server, "initialize", {"protocolVersion": PROTOCOL, "capabilities": {}})
    assert found["result"]["protocolVersion"] == PROTOCOL
    assert "tools" in found["result"]["capabilities"]
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    tools = call(server, "tools/list")["result"]["tools"]
    names = {t["name"] for t in tools}
    assert names == {
        "list_projects",
        "get_design",
        "get_cost",
        "get_availability",
        "get_findings",
        "get_ai_design",
        "get_ai_evaluation",
        "get_ai_learning_path",
        "start_generation",
        "generation_status",
    }
    assert all(t["description"] and t["inputSchema"]["type"] == "object" for t in tools)
    readonly = {t["name"] for t in tools if t["annotations"]["readOnlyHint"]}
    assert readonly == names - {"start_generation"}


def test_read_tools_go_through_the_api() -> None:
    api = FakeApi()
    server = Server(api)
    design, error = tool(server, "get_design", project_id="p1")
    assert not error and design["version"] == 3
    cost, _ = tool(server, "get_cost", project_id="p1", cloud="azure")
    assert cost["totals"]["on_demand"] == "812.40"
    assert api.calls[-1][1] == "/v1/engines/evaluate?cloud=azure"
    assert api.calls[-1][2] == {"nodes": [{"id": "db"}], "edges": []}
    findings, _ = tool(server, "get_findings", project_id="p1")
    assert findings["medium"] == 1


def test_generation_starts_a_validated_export() -> None:
    api = FakeApi()
    server = Server(api)
    job, _ = tool(server, "start_generation", project_id="p1", cloud="gcp")
    assert job["id"] == "job1" and ("POST", "/v1/projects/p1/export?cloud=gcp", None) in api.calls
    status, _ = tool(server, "generation_status", job_id="job1")
    assert status["status"] == "passed"


def test_bad_input_is_an_error_result_not_a_crash() -> None:
    server = Server(FakeApi())
    _, error = tool(server, "get_cost", project_id="p1", cloud="oracle")
    assert error
    _, error = tool(server, "get_design", project_id="../../etc")
    assert error
    found = call(server, "tools/call", {"name": "drop_tables", "arguments": {}})
    assert found["error"]["code"] == -32602
    assert call(server, "nope")["error"]["code"] == -32601


def test_serve_reads_and_writes_one_message_per_line() -> None:
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "x"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "ping"},
    ]
    source = io.StringIO("".join(json.dumps(m) + "\n" for m in lines) + "not json\n")
    sink = io.StringIO()
    serve(Server(FakeApi()), source, sink)
    out = [json.loads(line) for line in sink.getvalue().splitlines()]
    assert [m.get("id") for m in out] == [1, 2, None]
    assert out[0]["result"]["protocolVersion"] == PROTOCOL  # an unknown version gets ours
    assert out[2]["error"]["code"] == -32700


def test_the_tools_match_the_real_api(tmp_path: Path) -> None:
    store = Store(tmp_path / "mcp.db")
    app.dependency_overrides[get_store] = lambda: store
    try:
        client = TestClient(app)
        ir = json.loads((GOLDEN / "three_tier.json").read_text("utf-8"))
        pid = client.post("/v1/projects", json={"name": "Shop", "ir": ir}).json()["id"]

        def api(method: str, path: str, body: Any = None) -> Any:
            response = client.request(method, path, json=body)
            if response.status_code >= 400:
                raise ApiError(response.status_code, response.text)
            return response.json()

        server = Server(api)
        projects, _ = tool(server, "list_projects")
        assert [p["id"] for p in projects] == [pid]
        cost, error = tool(server, "get_cost", project_id=pid)
        assert not error and Decimal(cost["totals"]["on_demand"]) > 0
        availability, _ = tool(server, "get_availability", project_id=pid)
        assert availability["composite_pct"]
        findings, _ = tool(server, "get_findings", project_id=pid)
        assert "findings" in findings
        _, error = tool(server, "get_design", project_id="nosuchproject")
        assert error

        # AI projects (AFR-16)
        ai = json.loads(
            (Path(__file__).parent / "fixtures" / "ai" / "rag_chatbot.json").read_text()
        )
        aid = client.post("/v1/ai/projects", json={"name": "Help", "ir": ai}).json()["id"]
        listed, _ = tool(server, "list_projects")
        assert {p["id"]: p["domain"] for p in listed}[aid] == "ai"
        design, error = tool(server, "get_ai_design", project_id=aid)
        assert not error and design["ir"]["domain"] == "ai"
        found, error = tool(server, "get_ai_evaluation", project_id=aid, lens="aws")
        assert not error and found["lens"] == "aws" and "findings" in found["review"]
        path, error = tool(server, "get_ai_learning_path", project_id=aid)
        assert not error and path["lessons"]
        _, error = tool(server, "get_ai_evaluation", project_id=aid, lens="mars")
        assert error
    finally:
        app.dependency_overrides.clear()
