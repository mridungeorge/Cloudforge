"""Retries follow config/llm.yaml, and model capabilities are read at start-up. Covers NFR-15 and
brief section 17 (retries on the listed statuses with exponential jitter; read the Models API)."""

from types import SimpleNamespace
from typing import Any

import httpx2 as httpx
import pytest
from cloudforge.llm.client import LLMClient, LLMError, RetryTransport, backoff
from cloudforge.llm.config import Retries, load_config


def transport(statuses: list[int], retries: Retries) -> tuple[RetryTransport, list[float]]:
    waits: list[float] = []
    answers = [httpx.Response(s) for s in statuses]
    inner = httpx.MockTransport(lambda request: answers.pop(0))
    return RetryTransport(retries, inner, sleep=waits.append), waits


def send(t: RetryTransport) -> int:
    return t.handle_request(httpx.Request("POST", "https://api.example/v1/messages")).status_code


def test_only_the_listed_statuses_are_retried() -> None:
    settings = Retries(max=4, backoff="exponential_jitter", on_status=[429, 500, 529])
    t, waits = transport([529, 429, 200], settings)
    assert send(t) == 200 and len(waits) == 2
    t, waits = transport([503, 200], settings)
    assert send(t) == 503 and waits == []  # 503 is not on the list, so it is not retried


def test_retries_stop_at_the_configured_count() -> None:
    settings = Retries(max=2, backoff="exponential_jitter", on_status=[529])
    t, waits = transport([529, 529, 529, 200], settings)
    assert send(t) == 529 and len(waits) == 2


def test_backoff_grows_with_jitter_and_honours_a_short_retry_after() -> None:
    for attempt in range(6):
        ceiling = min(8.0, 0.5 * 2**attempt)
        assert ceiling / 2 <= backoff(attempt) <= ceiling
    assert backoff(0, "3") == 3.0
    assert backoff(0, "600") <= 0.5  # a long Retry-After falls back to the backoff


def test_the_default_client_uses_the_configured_retries_only() -> None:
    sdk = LLMClient(load_config(), provider="anthropic").client
    assert sdk.max_retries == 0
    assert isinstance(sdk._client._transport, RetryTransport)


def model(max_tokens: int, effort: bool = True, schema: bool = True, life: str = "active") -> Any:
    yes = SimpleNamespace(supported=True)
    level = SimpleNamespace(supported=effort)
    caps = SimpleNamespace(
        effort=SimpleNamespace(
            supported=effort, low=level, medium=level, high=level, xhigh=level, max=level
        ),
        structured_outputs=SimpleNamespace(supported=schema),
        thinking=yes,
    )
    return SimpleNamespace(
        max_tokens=max_tokens, capabilities=caps, lifecycle=life, retires_at="2027-06-01"
    )


class Models:
    def __init__(self, info: Any) -> None:
        self.info = info

    def retrieve(self, model: str) -> Any:
        return self.info


def checked(info: Any) -> list[str]:
    llm = LLMClient(load_config(), SimpleNamespace(models=Models(info)))
    return llm.verify_models()


def test_capabilities_that_fit_pass() -> None:
    assert checked(model(128_000)) == []


def test_a_task_asking_for_more_tokens_than_the_model_gives_fails() -> None:
    with pytest.raises(LLMError, match="max_tokens"):
        checked(model(100))


def test_a_task_using_effort_on_a_model_without_it_fails() -> None:
    with pytest.raises(LLMError, match="effort"):
        checked(model(128_000, effort=False))


def test_a_deprecated_model_is_a_warning() -> None:
    warnings = checked(model(128_000, life="deprecated"))
    assert warnings and "retires 2027-06-01" in warnings[0]
