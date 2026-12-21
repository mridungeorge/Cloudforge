"""An OpenAI-compatible chat endpoint (NVIDIA's hosted API or a self-hosted NIM) dressed as the
small part of the Anthropic SDK that LLMClient uses: ``messages.create``, ``messages.stream``,
``beta.messages.stream`` and ``models.retrieve``. Requests arrive in Anthropic's shape and replies
leave in it, so nothing above LLMClient knows which provider answered.

Prompt caching, effort and refusal fallbacks have no equivalent there and are dropped. Reasoning
text (``reasoning_content`` or ``<think>`` blocks) is never shown or kept.
"""

import json
import os
import random
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2

from cloudforge.llm.config import LLMConfig, Provider

_RETRY_ALSO = {502, 503, 504}
_STOP = {
    "stop": "end_turn",
    "tool_calls": "tool_use",
    "function_call": "tool_use",
    "length": "max_tokens",
    "content_filter": "refusal",
}
_ERRORS: dict[int, type[anthropic.APIStatusError]] = {
    400: anthropic.BadRequestError,
    401: anthropic.AuthenticationError,
    403: anthropic.PermissionDeniedError,
    404: anthropic.NotFoundError,
    422: anthropic.UnprocessableEntityError,
    429: anthropic.RateLimitError,
}
INVALID_ARGUMENTS = "__invalid_arguments__"


@dataclass
class TextBlock:
    text: str
    type: str = "text"


@dataclass
class ToolUseBlock:
    id: str
    name: str
    input: dict[str, Any]
    type: str = "tool_use"


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0


@dataclass
class Message:
    model: str
    content: list[Any]
    stop_reason: str
    usage: Usage = field(default_factory=Usage)


def _get(block: Any, key: str) -> Any:
    return block.get(key) if isinstance(block, dict) else getattr(block, key, None)


def _result_text(block: Any) -> str:
    content = _get(block, "content")
    if isinstance(content, list):
        content = "\n\n".join(_get(b, "text") or "" for b in content if _get(b, "type") == "text")
    text = content or ""
    return f"Error: {text}" if _get(block, "is_error") else text


def _messages(system: Any, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if isinstance(system, list):
        system = "\n\n".join(_get(b, "text") or "" for b in system if _get(b, "type") == "text")
    if system:
        out.append({"role": "system", "content": system})
    for message in messages:
        role, content = message["role"], message["content"]
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        texts = [_get(b, "text") or "" for b in content if _get(b, "type") == "text"]
        if role == "assistant":
            calls = [
                {
                    "id": _get(b, "id"),
                    "type": "function",
                    "function": {
                        "name": _get(b, "name"),
                        "arguments": json.dumps(_get(b, "input")),
                    },
                }
                for b in content
                if _get(b, "type") == "tool_use"
            ]
            reply: dict[str, Any] = {"role": "assistant", "content": "".join(texts) or None}
            if calls:
                reply["tool_calls"] = calls
            out.append(reply)
            continue
        # Tool results must follow the assistant turn that asked for them.
        for block in content:
            if _get(block, "type") == "tool_result":
                out.append(
                    {
                        "role": "tool",
                        "tool_call_id": _get(block, "tool_use_id"),
                        "content": _result_text(block),
                    }  # fmt: skip
                )
        if texts:
            out.append({"role": "user", "content": "\n\n".join(texts)})
    return out


def _tool_choice(choice: Any) -> Any:
    kind = (choice or {}).get("type", "auto")
    if kind == "any":
        return "required"
    if kind == "tool":
        return {"type": "function", "function": {"name": choice["name"]}}
    return kind


def translate(request: dict[str, Any], stream: bool) -> dict[str, Any]:
    """An Anthropic Messages request as a chat-completions request."""
    out: dict[str, Any] = {
        "model": request["model"],
        "max_tokens": request["max_tokens"],
        "messages": _messages(request.get("system"), request["messages"]),
    }
    tools = [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": t["input_schema"],
                # Accepted by NVIDIA's API (probed 2026-12-04); without it a model added a
                # property the schema forbids.
                **({"strict": True} if t.get("strict") else {}),
            },
        }
        for t in request.get("tools") or []
        if "input_schema" in t
    ]
    if tools:
        out["tools"] = tools
        out["tool_choice"] = _tool_choice(request.get("tool_choice"))
    schema = ((request.get("output_config") or {}).get("format") or {}).get("schema")
    if schema is not None:
        out["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "reply", "schema": schema, "strict": True},
        }
    if stream:
        out["stream"] = True
        out["stream_options"] = {"include_usage": True}
    return out


class Visible:
    """Drops ``<think>...</think>`` spans from text that arrives in pieces."""

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self) -> None:
        self.buffer = ""
        self.inside = False
        self.shown = False

    def feed(self, piece: str) -> str:
        self.buffer += piece
        out = ""
        while self.buffer:
            if self.inside:
                end = self.buffer.find(self.CLOSE)
                if end < 0:
                    self.buffer = self.buffer[-(len(self.CLOSE) - 1) :]
                    break
                self.buffer = self.buffer[end + len(self.CLOSE) :]
                self.inside = False
                continue
            start = self.buffer.find(self.OPEN)
            if start >= 0:
                out += self.buffer[:start]
                self.buffer = self.buffer[start + len(self.OPEN) :]
                self.inside = True
                continue
            hold = next(
                (
                    n
                    for n in range(len(self.OPEN) - 1, 0, -1)
                    if self.buffer.endswith(self.OPEN[:n])
                ),
                0,
            )
            out += self.buffer[: len(self.buffer) - hold]
            self.buffer = self.buffer[len(self.buffer) - hold :]
            break
        return self._show(out)

    def flush(self) -> str:
        out = "" if self.inside else self.buffer
        self.buffer = ""
        return self._show(out)

    def _show(self, text: str) -> str:
        if not self.shown:
            text = text.lstrip()
            self.shown = bool(text)
        return text


def _arguments(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = None
    # The tool's own validation rejects this, and the model sees why and can try again.
    return data if isinstance(data, dict) else {INVALID_ARGUMENTS: raw}


def _usage(raw: dict[str, Any] | None) -> Usage:
    raw = raw or {}
    return Usage(raw.get("prompt_tokens") or 0, raw.get("completion_tokens") or 0)


def _stop(finish: str | None, has_calls: bool) -> str:
    stop = _STOP.get(finish or "stop", "end_turn")
    return "tool_use" if has_calls and stop == "end_turn" else stop


def to_message(data: dict[str, Any], model: str) -> Message:
    choice = (data.get("choices") or [{}])[0]
    reply = choice.get("message") or {}
    visible = Visible()
    text = visible.feed(reply.get("content") or "") + visible.flush()
    content: list[Any] = [TextBlock(text)] if text else []
    calls = reply.get("tool_calls") or []
    for n, call in enumerate(calls):
        function = call.get("function") or {}
        content.append(
            ToolUseBlock(
                call.get("id") or f"call_{n}",
                function.get("name") or "",
                _arguments(function.get("arguments")),
            )  # fmt: skip
        )
    return Message(model, content, _stop(choice.get("finish_reason"), bool(calls)),
                   _usage(data.get("usage")))  # fmt: skip


def _status_error(response: httpx2.Response) -> anthropic.APIStatusError:
    try:
        body: Any = response.json()
    except ValueError:
        body = None
    detail = response.text[:300] if response.text else response.reason_phrase
    error = _ERRORS.get(response.status_code)
    if error is None:
        error = (
            anthropic.InternalServerError
            if response.status_code >= 500
            else anthropic.APIStatusError
        )
    return error(f"{response.status_code}: {detail}", response=response, body=body)


class _Stream:
    def __init__(self, owner: "CompatClient", request: dict[str, Any]) -> None:
        self.owner = owner
        self.model = request["model"]
        self.payload = owner.translate(request, stream=True)
        self.response: httpx2.Response | None = None
        self.texts: list[str] = []
        self.calls: dict[int, dict[str, str]] = {}
        self.finish: str | None = None
        self.usage: dict[str, Any] | None = None

    def __enter__(self) -> "_Stream":
        self.response = self.owner.post(self.payload, stream=True)
        return self

    def __exit__(self, *_: object) -> None:
        if self.response is not None:
            self.response.close()

    @property
    def text_stream(self) -> Iterator[str]:
        """A connection lost or silent part-way is the provider's failure, not a crash."""
        assert self.response is not None
        try:
            yield from self._pieces(self.response)
        except httpx2.TransportError as error:
            raise anthropic.APIConnectionError(request=self.response.request) from error

    def _pieces(self, response: httpx2.Response) -> Iterator[str]:
        visible = Visible()
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            chunk = json.loads(data)
            if "error" in chunk:
                # The status line already said 200, so only this tells us the provider failed.
                raise anthropic.APIConnectionError(
                    message=f"stream failed: {str(chunk['error'])[:300]}", request=response.request
                )
            self.usage = chunk.get("usage") or self.usage
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                if piece := visible.feed(delta.get("content") or ""):
                    self.texts.append(piece)
                    yield piece
                for call in delta.get("tool_calls") or []:
                    slot = self.calls.setdefault(
                        call.get("index", 0), {"id": "", "name": "", "arguments": ""}
                    )
                    slot["id"] = slot["id"] or call.get("id") or ""
                    function = call.get("function") or {}
                    slot["name"] = slot["name"] or function.get("name") or ""
                    slot["arguments"] += function.get("arguments") or ""
                self.finish = choice.get("finish_reason") or self.finish
        if tail := visible.flush():
            self.texts.append(tail)
            yield tail

    def get_final_message(self) -> Message:
        text = "".join(self.texts)
        content: list[Any] = [TextBlock(text)] if text else []
        for n in sorted(self.calls):
            slot = self.calls[n]
            content.append(
                ToolUseBlock(slot["id"] or f"call_{n}", slot["name"], _arguments(slot["arguments"]))
            )
        return Message(
            self.model, content, _stop(self.finish, bool(self.calls)), _usage(self.usage)
        )


class _Messages:
    def __init__(self, owner: "CompatClient") -> None:
        self.owner = owner

    def create(self, **request: Any) -> Message:
        response = self.owner.post(self.owner.translate(request, stream=False), stream=False)
        return to_message(response.json(), request["model"])

    def stream(self, **request: Any) -> _Stream:
        return _Stream(self.owner, request)


class _Models:
    def __init__(self, owner: "CompatClient") -> None:
        self.owner = owner
        self.offered: set[str] | None = None

    def retrieve(self, model: str) -> str:
        from cloudforge.llm.client import LLMError

        if self.offered is None:
            response = self.owner.send("GET", "/models")
            self.offered = {m.get("id") for m in response.json().get("data", [])}
        if model not in self.offered:
            raise LLMError("bad_request", f"{model} is not offered by the model provider")
        return model


class CompatClient:
    def __init__(
        self,
        config: LLMConfig,
        provider: Provider,
        transport: httpx2.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        timeouts, retries = config.defaults.timeouts, config.defaults.retries
        base_url = (
            provider.base_url_env and os.environ.get(provider.base_url_env)
        ) or provider.base_url
        key = os.environ.get(provider.api_key_env)
        self.http = httpx2.Client(
            base_url=base_url,
            transport=transport,
            timeout=httpx2.Timeout(timeouts.total_s, connect=timeouts.connect_s),
            headers={"Authorization": f"Bearer {key}"} if key else {},
        )
        silence = provider.stream_silence_s or timeouts.total_s
        self.stream_timeout = httpx2.Timeout(silence, connect=timeouts.connect_s)
        self.no_reasoning = set(provider.no_reasoning)
        self.max_retries = retries.max
        self.retry_on = set(retries.on_status) | _RETRY_ALSO
        self.sleep = sleep
        self.messages = _Messages(self)
        self.beta = SimpleNamespace(messages=self.messages)
        self.models = _Models(self)

    def translate(self, request: dict[str, Any], stream: bool) -> dict[str, Any]:
        payload = translate(request, stream)
        if request["model"] in self.no_reasoning:
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        return payload

    def post(self, payload: dict[str, Any], stream: bool) -> httpx2.Response:
        return self.send("POST", "/chat/completions", payload, stream)

    def send(
        self, method: str, path: str, payload: dict[str, Any] | None = None, stream: bool = False
    ) -> httpx2.Response:
        from cloudforge.llm.client import note_retry

        for attempt in range(self.max_retries + 1):
            timeout = self.stream_timeout if stream else self.http.timeout
            request = self.http.build_request(method, path, json=payload, timeout=timeout)
            last = attempt == self.max_retries
            try:
                response = self.http.send(request, stream=stream)
            except httpx2.TransportError as error:
                # A model that stayed silent this long is not asked again: the fallback is.
                if last or isinstance(error, httpx2.ReadTimeout):
                    raise anthropic.APIConnectionError(request=request) from error
            else:
                if response.status_code < 400:
                    return response
                if last or response.status_code not in self.retry_on:
                    response.read()
                    if response.status_code == 400 and "DEGRADED" in response.text:
                        # The hosted model is out of service, not the request at fault.
                        raise anthropic.APIConnectionError(
                            message="the model is out of service", request=request
                        )
                    raise _status_error(response)
                response.close()
            note_retry(attempt + 1)
            self.sleep(min(8.0, 0.5 * 2**attempt) * random.uniform(0.5, 1.0))
        raise AssertionError("unreachable")
