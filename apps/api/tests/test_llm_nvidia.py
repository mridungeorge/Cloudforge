"""The OpenAI-compatible provider: NVIDIA's hosted API or a self-hosted NIM (brief section 17).
Covers NFR-15."""

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx2
import pytest
from cloudforge.llm.client import LLMClient, LLMError, credentials_available, data_notice
from cloudforge.llm.compat import CompatClient
from cloudforge.llm.config import load_config

Handler = Callable[[httpx2.Request], httpx2.Response]
SYSTEM = [{"type": "text", "text": "You design.", "cache_control": {"type": "ephemeral"}}]
TOOLS: list[dict[str, Any]] = [
    {
        "name": "add_node",
        "description": "Add one.",
        "input_schema": {"type": "object"},
        "strict": True,
    },
    {"name": "inspect", "input_schema": {"type": "object"}, "cache_control": {"type": "ephemeral"}},
]


def no_anthropic(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))


@pytest.fixture
def nvidia(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    no_anthropic(monkeypatch, tmp_path)
    monkeypatch.delenv("CLOUDFORGE_LLM_PROVIDER", raising=False)
    monkeypatch.setenv("NVIDIA_API_KEY", "test-only")


def client(*answers: httpx2.Response | Handler, sent: list[dict[str, Any]]) -> LLMClient:
    queue = list(answers)

    def handle(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST":
            sent.append(json.loads(request.content))
        answer = queue.pop(0)
        return answer(request) if callable(answer) else answer

    llm = LLMClient(load_config(), provider="nvidia")
    assert llm.provider_settings is not None
    llm._client = CompatClient(
        llm.config,
        llm.provider_settings,
        transport=httpx2.MockTransport(handle),
        sleep=lambda s: None,
    )
    return llm


def completion(content: str | None = "", tool_calls: list[Any] | None = None,
               finish: str = "stop", model: str = "m") -> httpx2.Response:  # fmt: skip
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return httpx2.Response(
        200,
        json={
            "model": model,
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 30},
        },
    )


def stream(*chunks: dict[str, Any]) -> httpx2.Response:
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    return httpx2.Response(
        200, content=body.encode(), headers={"content-type": "text/event-stream"}
    )


def delta(finish: str | None = None, **fields: Any) -> dict[str, Any]:
    return {"model": "m", "choices": [{"index": 0, "delta": fields, "finish_reason": finish}]}


def test_every_task_has_a_model_on_nvidia() -> None:
    config = load_config()
    resolved = config.for_provider("nvidia")
    assert set(resolved.tasks) == set(config.tasks)
    assert all("/" in t.model for t in resolved.tasks.values())
    assert all(t.refusal_fallbacks is None for t in resolved.tasks.values())
    # Measured live: these models explore more per turn, so the architect gets more rounds.
    assert (
        resolved.tasks["architect_turn"].max_tool_rounds
        > config.tasks["architect_turn"].max_tool_rounds
    )
    assert (
        resolved.tasks["deep_review"].max_tool_rounds == config.tasks["deep_review"].max_tool_rounds
    )
    # The judge is another model family from the architect it grades.
    judge, architect = resolved.tasks["eval_judge"].model, resolved.tasks["architect_turn"].model
    assert judge.split("/")[0] != architect.split("/")[0]


def test_provider_is_chosen_from_the_credentials(
    nvidia: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert LLMClient(load_config()).provider == "nvidia"
    assert credentials_available()
    monkeypatch.setenv("CLOUDFORGE_LLM_PROVIDER", "anthropic")
    assert LLMClient(load_config()).provider == "anthropic"
    monkeypatch.setenv("CLOUDFORGE_LLM_PROVIDER", "openai")
    with pytest.raises(ValueError, match="unknown model provider"):
        LLMClient(load_config())


def test_no_key_means_no_credentials(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    no_anthropic(monkeypatch, tmp_path)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.setenv("CLOUDFORGE_LLM_PROVIDER", "nvidia")
    assert not credentials_available()


def test_an_injected_anthropic_client_keeps_anthropic(nvidia: None) -> None:
    assert LLMClient(load_config(), object()).provider == "anthropic"


def test_a_tool_turn_is_translated_both_ways(nvidia: None) -> None:
    sent: list[dict[str, Any]] = []
    llm = client(
        stream(
            delta(role="assistant", content="Adding "),
            delta(content="a database."),
            delta(
                tool_calls=[
                    {
                        "index": 0,
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "add_node", "arguments": '{"kind": '},
                    }
                ]
            ),  # fmt: skip
            delta(tool_calls=[{"index": 0, "function": {"arguments": '"sql_database"}'}}]),
            delta(finish="tool_calls"),
            {"model": "m", "choices": [], "usage": {"prompt_tokens": 900, "completion_tokens": 40}},
        ),
        sent=sent,
    )
    history: list[dict[str, Any]] = [
        {"role": "user", "content": "Make it durable."},
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "Checking."},
                {"type": "tool_use", "id": "call_0", "name": "inspect", "input": {"id": "db"}},
            ],
        },  # fmt: skip
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "call_0",
                    "content": "found",
                    "is_error": False,
                },
                {"type": "text", "text": "Go on."},
            ],
        },  # fmt: skip
    ]
    seen: list[str] = []
    turn = llm.turn("architect_turn", system=SYSTEM, tools=TOOLS, messages=history,
                    on_text=seen.append)  # fmt: skip

    request = sent[0]
    assert request["model"] == llm.config.tasks["architect_turn"].model
    assert request["stream"] is True and request["stream_options"] == {"include_usage": True}
    assert request["max_tokens"] == llm.config.tasks["architect_turn"].max_tokens
    assert request["tool_choice"] == "auto"
    assert [t["function"]["name"] for t in request["tools"]] == ["add_node", "inspect"]
    # Strict tools stay strict, so the provider constrains the arguments to the schema.
    assert [t["function"].get("strict") for t in request["tools"]] == [True, None]
    assert "cache_control" not in json.dumps(request) and "fallbacks" not in request
    assert [m["role"] for m in request["messages"]] == [
        "system",
        "user",
        "assistant",
        "tool",
        "user",
    ]
    assert request["messages"][2]["tool_calls"][0]["function"] == {
        "name": "inspect", "arguments": '{"id": "db"}'}  # fmt: skip
    assert request["messages"][3] == {"role": "tool", "tool_call_id": "call_0", "content": "found"}

    assert "".join(seen) == "Adding a database."
    assert turn.stop_reason == "tool_use"
    use = turn.content[-1]
    assert (use.type, use.id, use.name, use.input) == (
        "tool_use", "call_1", "add_node", {"kind": "sql_database"})  # fmt: skip
    assert (turn.input_tokens, turn.output_tokens) == (900, 40)
    assert turn.first_token_ms is not None


def test_reasoning_is_never_shown(nvidia: None) -> None:
    sent: list[dict[str, Any]] = []
    llm = client(
        stream(
            delta(reasoning_content="the user wants"),
            delta(content="<think>private"),
            delta(content=" notes</think>"),
            delta(content="Here you are."),
            delta(finish="stop"),
        ),
        sent=sent,
    )
    seen: list[str] = []
    turn = llm.turn("architect_turn", system=SYSTEM, tools=[], messages=[
        {"role": "user", "content": "hi"}], on_text=seen.append)  # fmt: skip
    assert "".join(seen) == "Here you are."
    assert [b.text for b in turn.content] == ["Here you are."]
    assert "tools" not in sent[0]


def test_structured_replies_use_the_schema(nvidia: None) -> None:
    sent: list[dict[str, Any]] = []
    llm = client(completion('<think>hm</think>{"intent": "design"}'), sent=sent)
    schema = {"type": "object", "properties": {"intent": {"type": "string"}}}
    data, turn = llm.structured(
        "intent_router", system=SYSTEM, messages=[{"role": "user", "content": "x"}], schema=schema
    )
    assert data == {"intent": "design"}
    assert sent[0]["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "reply", "schema": schema, "strict": True},
    }
    assert "stream" not in sent[0] and turn.cost_usd == Decimal(0)


def test_bad_tool_arguments_reach_the_tool_as_an_error(nvidia: None) -> None:
    calls = [
        {"id": "c", "type": "function", "function": {"name": "add_node", "arguments": "{oops"}}
    ]
    llm = client(completion(None, calls, finish="tool_calls"), sent=[])
    _, turn = llm._create_with({"model": "m", "max_tokens": 5, "messages": [
        {"role": "user", "content": "x"}]})  # fmt: skip
    assert turn.content[0].input == {"__invalid_arguments__": "{oops"}


@pytest.mark.parametrize(
    ("finish", "code"), [("length", "max_tokens"), ("content_filter", "refusal")]
)
def test_cut_off_and_filtered_replies_are_failures(nvidia: None, finish: str, code: str) -> None:
    llm = client(completion("partial", finish=finish), sent=[])
    with pytest.raises(LLMError) as error:
        llm.text("blueprint_section", system=SYSTEM, messages=[{"role": "user", "content": "x"}])
    assert error.value.code == code


def test_overload_is_retried_then_the_fallback_answers(nvidia: None) -> None:
    sent: list[dict[str, Any]] = []
    busy = httpx2.Response(503, json={"detail": "busy"})
    retries = load_config().defaults.retries.max
    llm = client(
        *[busy] * (retries + 1), stream(delta(content="ok"), delta(finish="stop")), sent=sent
    )
    turn = llm.turn(
        "architect_turn",
        system=SYSTEM,
        tools=TOOLS,
        messages=[{"role": "user", "content": "x"}],
        on_text=lambda s: None,
    )
    task = llm.config.tasks["architect_turn"]
    assert [r["model"] for r in sent] == [task.model] * (retries + 1) + [task.fallback_model]
    assert turn.used_fallback is True and turn.retries == 0


@pytest.mark.parametrize("status", [404, 410])
def test_a_retired_model_is_answered_by_the_fallback(nvidia: None, status: int) -> None:
    """NVIDIA withdrew the architect's model in December 2026 and every chat turn failed."""
    sent: list[dict[str, Any]] = []
    gone = httpx2.Response(status, json={"title": "Gone", "detail": "end of life"})
    llm = client(gone, stream(delta(content="ok"), delta(finish="stop")), sent=sent)
    turn = llm.turn(
        "architect_turn",
        system=SYSTEM,
        tools=TOOLS,
        messages=[{"role": "user", "content": "x"}],
        on_text=lambda s: None,
    )
    task = llm.config.tasks["architect_turn"]
    assert [r["model"] for r in sent] == [task.model, task.fallback_model]
    assert turn.used_fallback is True


def test_a_rejected_key_is_an_auth_error(nvidia: None) -> None:
    llm = client(httpx2.Response(401, json={"detail": "Unauthorized"}), sent=[])
    with pytest.raises(LLMError) as error:
        llm.text("blueprint_section", system=SYSTEM, messages=[{"role": "user", "content": "x"}])
    assert error.value.code == "auth"


def test_models_are_checked_against_the_catalogue(nvidia: None) -> None:
    ids = {t.model for t in load_config().for_provider("nvidia").tasks.values()}
    ids |= {t.fallback_model for t in load_config().for_provider("nvidia").tasks.values()
            if t.fallback_model}  # fmt: skip
    listing = httpx2.Response(200, json={"data": [{"id": i} for i in sorted(ids)]})
    client(listing, sent=[]).verify_models()
    with pytest.raises(LLMError, match="not offered"):
        client(httpx2.Response(200, json={"data": []}), sent=[]).verify_models()


def test_people_are_told_who_receives_their_text(
    nvidia: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Threat T-08. NVIDIA's trial terms bar personal data and allow use for improving models."""
    trial = data_notice()
    assert "NVIDIA" in trial and "improve" in trial and "personal or confidential" in trial
    monkeypatch.setenv("NVIDIA_BASE_URL", "https://nim.example.com/v1")
    assert "NVIDIA" not in data_notice() and "personal or confidential" in data_notice()
    monkeypatch.setenv("CLOUDFORGE_LLM_PROVIDER", "anthropic")
    assert "Anthropic" in data_notice()


class _Stalls(httpx2.SyncByteStream):
    """A reply that starts and then goes quiet."""

    def __init__(self, *lines: bytes) -> None:
        self.lines = lines

    def __iter__(self) -> Any:
        yield from self.lines
        raise httpx2.ReadTimeout("quiet")


def _ask(llm: LLMClient, said: list[str]) -> Any:
    return llm.turn(
        "architect_turn",
        system=SYSTEM,
        tools=[],
        messages=[{"role": "user", "content": "hi"}],
        on_text=said.append,
    )


def test_a_reply_that_stalls_before_any_text_is_answered_by_the_fallback(nvidia: None) -> None:
    sent: list[dict[str, Any]] = []
    good = b'data: {"choices":[{"delta":{"content":"Hello"},"finish_reason":"stop"}]}\n\n'
    llm = client(
        httpx2.Response(200, stream=_Stalls()),
        httpx2.Response(200, content=good + b"data: [DONE]\n\n"),
        sent=sent,
    )
    said: list[str] = []
    assert _ask(llm, said).used_fallback and said == ["Hello"]
    assert sent[0]["model"] != sent[1]["model"]


def test_a_reply_that_stalls_half_way_is_a_clear_failure(nvidia: None) -> None:
    half = b'data: {"choices":[{"delta":{"content":"Hel"}}]}\n\n'
    llm = client(httpx2.Response(200, stream=_Stalls(half)), sent=[])
    with pytest.raises(LLMError) as error:
        _ask(llm, [])
    assert error.value.code == "unavailable"


def test_a_silent_model_is_not_asked_again_before_the_fallback(nvidia: None) -> None:
    sent: list[dict[str, Any]] = []

    def silent(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("quiet", request=request)

    good = b'data: {"choices":[{"delta":{"content":"Hi"},"finish_reason":"stop"}]}\n\n'
    llm = client(silent, httpx2.Response(200, content=good), sent=sent)
    assert _ask(llm, []).used_fallback and len(sent) == 2


def test_hidden_reasoning_is_off_where_the_config_says_so(nvidia: None) -> None:
    sent: list[dict[str, Any]] = []
    good = b'data: {"choices":[{"delta":{"content":"Hi"},"finish_reason":"stop"}]}\n\n'
    _ask(client(httpx2.Response(200, content=good), sent=sent), [])
    assert sent[0]["chat_template_kwargs"] == {"enable_thinking": False}


def test_a_model_out_of_service_is_answered_by_the_fallback(nvidia: None) -> None:
    """NVIDIA answers 400 while a hosted model is down (seen 2026-12-22)."""
    down = {"status": 400, "detail": "Function id 'x': DEGRADED function cannot be invoked"}
    good = b'data: {"choices":[{"delta":{"content":"Hi"},"finish_reason":"stop"}]}\n\n'
    llm = client(httpx2.Response(400, json=down), httpx2.Response(200, content=good), sent=[])
    assert _ask(llm, []).used_fallback


def test_a_failed_model_is_rested_so_the_next_step_does_not_wait_for_it(
    nvidia: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 1000.0
    monkeypatch.setattr("cloudforge.llm.client.time.monotonic", lambda: now)
    sent: list[dict[str, Any]] = []

    def silent(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("quiet", request=request)

    good = b'data: {"choices":[{"delta":{"content":"Hi"},"finish_reason":"stop"}]}\n\n'
    ok = [httpx2.Response(200, content=good) for _ in range(3)]
    llm = client(silent, *ok, sent=sent)
    first, second = _ask(llm, []), _ask(llm, [])
    assert first.used_fallback and second.used_fallback and len(sent) == 3
    now += 61
    assert not _ask(llm, []).used_fallback
    assert sent[3]["model"] == sent[0]["model"] != sent[1]["model"]


def test_tasks_without_tools_also_have_a_backup_model(nvidia: None) -> None:
    """NVIDIA throttled the main model for minutes at a time on 2026-12-22."""
    busy = [httpx2.Response(429, json={"title": "Too Many Requests"}) for _ in range(5)]
    answer = {"message": {"content": '{"intent": "research"}'}, "finish_reason": "stop"}
    ok = [httpx2.Response(200, json={"model": "m", "choices": [answer]}) for _ in range(2)]
    sent: list[dict[str, Any]] = []
    llm = client(*busy, *ok, sent=sent)
    ask = [{"role": "user", "content": "x"}]
    schema = {"type": "object"}
    for _ in range(2):
        found, turn = llm.structured("design_critic", system=[], messages=ask, schema=schema)
        assert found == {"intent": "research"} and turn.used_fallback
    models = [s["model"] for s in sent]
    assert len(set(models[:-2])) == 1 and models[-1] == models[-2] != models[0]


def test_an_error_inside_the_stream_is_answered_by_the_fallback(nvidia: None) -> None:
    """NVIDIA answers 200, then sends 503 as the first event (seen 2026-12-22)."""
    busy = b'data: {"error":{"message":"Service temporarily unavailable","code":503}}\n\n'
    good = b'data: {"choices":[{"delta":{"content":"Hi"},"finish_reason":"stop"}]}\n\n'
    llm = client(httpx2.Response(200, content=busy), httpx2.Response(200, content=good), sent=[])
    assert _ask(llm, []).used_fallback


def test_a_busy_model_is_asked_again_sooner_than_a_silent_one(
    nvidia: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 1000.0
    monkeypatch.setattr("cloudforge.llm.client.time.monotonic", lambda: now)
    busy = [httpx2.Response(429, json={}) for _ in range(5)]
    good = b'data: {"choices":[{"delta":{"content":"Hi"},"finish_reason":"stop"}]}\n\n'
    ok = [httpx2.Response(200, content=good) for _ in range(3)]
    llm = client(*busy, *ok, sent=[])
    assert _ask(llm, []).used_fallback and _ask(llm, []).used_fallback
    now += 16
    assert not _ask(llm, []).used_fallback
