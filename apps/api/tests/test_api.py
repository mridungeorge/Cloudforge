"""Phase 0 done-when: the IR round-trips through the API and JSON Schema."""

import json
from typing import Any

from cloudforge.ir.models import ArchitectureIR
from cloudforge.main import app
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

client = TestClient(app)


def test_health() -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_ir_round_trips_through_api_and_schema(three_tier: dict[str, Any]) -> None:
    schema = client.get("/v1/ir/schema").json()
    returned = client.post("/v1/ir/normalize", json=three_tier)
    assert returned.status_code == 200
    Draft202012Validator(schema).validate(returned.json())
    again = client.post("/v1/ir/normalize", json=returned.json())
    assert again.json() == returned.json()
    assert returned.json() == json.loads(
        ArchitectureIR.model_validate(three_tier).model_dump_json()
    )


def test_validate_endpoint(three_tier: dict[str, Any]) -> None:
    assert client.post("/v1/ir/validate", json=three_tier).json() == {
        "valid": True,
        "issues": [],
    }
    three_tier["edges"][0]["to"] = "db"
    body = client.post("/v1/ir/validate", json=three_tier).json()
    assert body["valid"] is False
    assert body["issues"][0]["code"] == "public_edge_to_private_kind"


def test_schema_errors_are_422(three_tier: dict[str, Any]) -> None:
    del three_tier["project"]
    assert client.post("/v1/ir/validate", json=three_tier).status_code == 422


def test_catalog_endpoint() -> None:
    body = client.get("/v1/catalog").json()
    assert body["version"]
    assert {k["kind"] for k in body["kinds"]} >= {"network", "vm_group"}
