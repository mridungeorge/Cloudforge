"""Sandbox slots shared by cloud and AI exports (NFR-05)."""

from collections import OrderedDict
from types import SimpleNamespace
from typing import Any

import pytest
from cloudforge import export_slots
from fastapi import HTTPException


def job(state: str, project: str = "p", user: str = "u") -> Any:
    return SimpleNamespace(status=SimpleNamespace(status=state), project_id=project, user_id=user)


@pytest.fixture
def tables(monkeypatch: pytest.MonkeyPatch) -> tuple[OrderedDict[str, Any], OrderedDict[str, Any]]:
    cloud: OrderedDict[str, Any] = OrderedDict()
    ai: OrderedDict[str, Any] = OrderedDict()
    monkeypatch.setattr(export_slots, "_tables", [cloud, ai])
    return cloud, ai


def test_one_running_export_per_person(tables: tuple[Any, Any]) -> None:
    cloud, ai = tables
    cloud["a"] = job("running", user="alice")
    with pytest.raises(HTTPException) as refused:
        export_slots.claim("alice")
    assert refused.value.status_code == 429
    export_slots.claim("bob")  # someone else still gets the other slot


def test_cloud_and_ai_exports_share_the_slots(
    tables: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    cloud, ai = tables
    monkeypatch.setenv("CLOUDFORGE_MAX_SANDBOXES", "2")
    cloud["a"] = job("running", user="alice")
    ai["b"] = job("running", user="bob")
    with pytest.raises(HTTPException):
        export_slots.claim("carol")
    monkeypatch.setenv("CLOUDFORGE_MAX_SANDBOXES", "3")
    export_slots.claim("carol")


def test_a_designs_newest_bundle_outlasts_other_peoples_exports() -> None:
    table: OrderedDict[str, Any] = OrderedDict()
    table["mine"] = job("passed", project="a")
    for i in range(5):
        table[f"theirs{i}"] = job("passed", project="b")
    export_slots.trim(table, kept=3)
    assert "mine" in table  # project a's only bundle stays
    assert list(table) == ["mine", "theirs3", "theirs4"]
