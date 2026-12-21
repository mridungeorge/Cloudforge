"""LLMClient and config/llm.yaml (brief section 17). Covers NFR-15."""

from decimal import Decimal

import anthropic
import httpx2
import pytest
from cloudforge.llm.client import LLMClient, LLMError, count_retries
from cloudforge.llm.config import load_config
from scripted_model import FakeAnthropic, reply, text, tool_use

TASKS = {
    "architect_turn",
    "ai_architect_turn",
    "deep_review",
    "intent_router",
    "requirements_extract",
    "design_critic",
    "blueprint_section",
    "research_extract",
    "eval_judge",
}
MESSAGES = [{"role": "user", "content": "hi"}]


def overloaded() -> anthropic.APIStatusError:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx2.Response(529, request=request)
    return anthropic.APIStatusError("overloaded", response=response, body=None)


def call(client: LLMClient, seen: list[str] | None = None, tools: bool = True):  # type: ignore[no-untyped-def]
    return client.turn(
        "architect_turn",
        system=[{"type": "text", "text": "s"}],
        tools=[{"name": "a", "input_schema": {}}] if tools else [],
        messages=MESSAGES,
        on_text=(seen if seen is not None else []).append,
    )


def test_config_names_exactly_the_eight_tasks() -> None:
    config = load_config()
    assert set(config.tasks) == TASKS
    assert config.tasks["architect_turn"].model == "claude-opus-5-5"
    assert config.budgets.per_turn_usd == Decimal("0.50")


def test_request_shape_follows_the_config() -> None:
    fake = FakeAnthropic(reply(text("hello there")))
    seen: list[str] = []
    result = call(LLMClient(load_config(), fake), seen)
    sent = fake.requests[0]
    assert sent["model"] == "claude-opus-5-5"
    assert sent["max_tokens"] == 8000
    assert sent["output_config"] == {"effort": "medium"}
    assert sent["tool_choice"] == {"type": "auto"}
    assert sent["cache_control"] == {"type": "ephemeral"}
    assert sent["fallbacks"] == "default"
    # Thinking is adaptive and temperature is left unset on these models.
    assert "temperature" not in sent and "thinking" not in sent
    assert "".join(seen) == "hello there"
    assert result.used_fallback is False
    # 100 input at $4 and 50 output at $20 per million
    assert result.cost_usd == Decimal("0.0014")


def test_unknown_task_is_refused() -> None:
    client = LLMClient(load_config(), FakeAnthropic())
    with pytest.raises(KeyError):
        client.turn(
            "improvise",  # type: ignore[arg-type]
            system=[],
            tools=[],
            messages=MESSAGES,
            on_text=print,
        )


def test_overload_uses_the_fallback_model() -> None:
    fake = FakeAnthropic(overloaded(), reply(text("ok"), model="claude-sonnet-5-5"))
    result = call(LLMClient(load_config(), fake))
    assert [r["model"] for r in fake.requests] == ["claude-opus-5-5", "claude-sonnet-5-5"]
    assert result.used_fallback is True


def test_provider_down_is_one_clear_error() -> None:
    fake = FakeAnthropic(overloaded(), overloaded())
    with pytest.raises(LLMError) as error:
        call(LLMClient(load_config(), fake))
    assert error.value.code == "unavailable"


@pytest.mark.parametrize(
    ("message", "code"),
    [
        (reply(text("no"), stop_reason="refusal"), "refusal"),
        (reply(tool_use("a", {}), stop_reason="max_tokens"), "max_tokens"),
    ],
)
def test_refusal_and_truncation_are_failures(message: object, code: str) -> None:
    with pytest.raises(LLMError) as error:
        call(LLMClient(load_config(), FakeAnthropic(message)))
    assert error.value.code == code
    assert error.value.cost_usd > 0  # the failed call was still billed


def test_unknown_served_model_is_costed_at_the_dearest_rate() -> None:
    fake = FakeAnthropic(reply(text("ok"), model="claude-something-else"))
    assert call(LLMClient(load_config(), fake)).cost_usd == Decimal("0.0028")


def test_retries_taken_by_the_sdk_are_counted() -> None:
    """The SDK retries an overloaded reply itself; the call still records how many it took."""
    answers = [
        httpx2.Response(529, json={"type": "error", "error": {"type": "overloaded_error"}}),
        httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-haiku-5-5",
                "content": [{"type": "text", "text": "ok"}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 3, "output_tokens": 1},
            },
        ),
    ]
    transport = httpx2.MockTransport(lambda request: answers.pop(0))
    sdk = anthropic.Anthropic(
        api_key="test-only",
        max_retries=2,
        http_client=anthropic.DefaultHttpxClient(
            transport=transport, event_hooks={"request": [count_retries]}
        ),
    )
    request = {"model": "claude-haiku-5-5", "max_tokens": 10, "messages": MESSAGES}
    _, turn = LLMClient(load_config(), sdk)._create_with(request)
    assert turn.retries == 1 and answers == []  # one overloaded attempt, then the answer


def test_the_default_client_counts_retries() -> None:
    hooks = LLMClient(load_config()).client._client._event_hooks["request"]
    assert count_retries in hooks
