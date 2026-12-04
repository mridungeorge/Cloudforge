"""Model ids are checked against the Models API when the API starts (brief section 8)."""

import logging

import pytest
from cloudforge import main
from cloudforge.llm.client import LLMClient
from fastapi.testclient import TestClient


def start() -> None:
    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200


def test_models_are_checked_when_credentials_are_set(monkeypatch: pytest.MonkeyPatch) -> None:
    checked: list[bool] = []
    monkeypatch.setattr(main, "credentials_available", lambda: True)

    def verify(self: LLMClient) -> list[str]:
        checked.append(True)
        return []

    monkeypatch.setattr(LLMClient, "verify_models", verify)
    start()
    assert checked == [True]


def test_no_call_is_made_without_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "credentials_available", lambda: False)
    monkeypatch.setattr(LLMClient, "verify_models", lambda self: pytest.fail("called"))
    start()


def test_a_failed_check_is_logged_and_the_api_still_starts(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(self: LLMClient) -> None:
        raise RuntimeError("no such model: claude-nope")

    monkeypatch.setattr(main, "credentials_available", lambda: True)
    monkeypatch.setattr(LLMClient, "verify_models", broken)
    with caplog.at_level(logging.ERROR):
        start()
    assert "claude-nope" in caplog.text
