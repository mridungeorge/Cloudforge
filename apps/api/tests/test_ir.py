"""IR contract (brief section 4). Covers FR-06."""

import json
from decimal import Decimal
from typing import Any

import pytest
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.schema import ir_json_schema
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from .conftest import ROOT, read_fixture


@pytest.mark.parametrize("name", ["three_tier.json", "brief_example.json"])
def test_round_trip_is_stable(name: str) -> None:
    first = ArchitectureIR.model_validate(read_fixture(name))
    dumped = first.model_dump_json()
    assert ArchitectureIR.model_validate_json(dumped) == first
    assert ArchitectureIR.model_validate_json(dumped).model_dump_json() == dumped


@pytest.mark.parametrize("name", ["three_tier.json", "brief_example.json"])
def test_input_and_output_satisfy_json_schema(name: str) -> None:
    validator = Draft202012Validator(ir_json_schema())
    raw = read_fixture(name)
    validator.validate(raw)
    validator.validate(json.loads(ArchitectureIR.model_validate(raw).model_dump_json()))


def test_edges_use_from_and_money_is_decimal(three_tier: dict[str, Any]) -> None:
    ir = ArchitectureIR.model_validate(three_tier)
    out = json.loads(ir.model_dump_json())
    assert out["edges"][0]["from"] == "internet"
    assert "from_" not in out["edges"][0]
    assert ir.requirements.budget_monthly_usd == Decimal(3000)
    assert out["requirements"]["budget_monthly_usd"] == 3000


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("schema_version",), "2.0"),
        (("surprise",), 1),
        (("requirements", "priorities"), ["cost_first"] * 2),
        (
            ("requirements", "priorities"),
            ["cost_first", "security_first", "recovery_first", "simplicity_first"],
        ),
        (("placement", "zones"), 0),
        (("requirements", "availability_target_pct"), 101),
    ],
)
def test_rejects_bad_documents(
    three_tier: dict[str, Any], path: tuple[str, ...], value: object
) -> None:
    target = three_tier
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ValidationError):
        ArchitectureIR.model_validate(three_tier)


def test_committed_schema_is_current() -> None:
    committed = ROOT / "apps" / "web" / "schema" / "ir.schema.json"
    assert json.loads(committed.read_text(encoding="utf-8")) == ir_json_schema(), (
        "run: python tasks.py schemas"
    )
