"""A stand-in for the anthropic client, for tests and the offline evals. It replays replies."""

import json
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any


def text(value: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=value)


def tool_use(name: str, tool_input: dict[str, Any], tool_id: str = "t1") -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=tool_id, name=name, input=tool_input)


def reply(
    *blocks: SimpleNamespace,
    stop_reason: str | None = None,
    model: str = "claude-opus-5-5",
    input_tokens: int = 100,
    output_tokens: int = 50,
) -> SimpleNamespace:
    if stop_reason is None:
        stop_reason = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
    usage = SimpleNamespace(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_creation_input_tokens=0,
        cache_read_input_tokens=0,
    )
    return SimpleNamespace(content=list(blocks), stop_reason=stop_reason, model=model, usage=usage)


class _Stream:
    def __init__(self, message: SimpleNamespace) -> None:
        self.message = message

    def __enter__(self) -> "_Stream":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    @property
    def text_stream(self) -> Iterator[str]:
        for block in self.message.content:
            if block.type == "text":
                for start in range(0, len(block.text), 7):
                    yield block.text[start : start + 7]

    def get_final_message(self) -> SimpleNamespace:
        return self.message


class FakeAnthropic:
    """``replies`` are messages or exceptions, used in order."""

    def __init__(self, *replies: Any, route: str | None = None) -> None:
        self.replies = list(replies)
        self.requests: list[dict[str, Any]] = []
        # With ``route`` set, intent_router calls are answered with that intent and kept apart
        # in ``routed``, so a chat script lists only the architect's replies.
        self.route = route
        self.routed: list[dict[str, Any]] = []
        self.messages = SimpleNamespace(stream=self._stream, create=self._create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _create(self, **request: Any) -> SimpleNamespace:
        schema = request.get("output_config", {}).get("format", {}).get("schema", {})
        if self.route and "intent" in schema.get("properties", {}):
            self.routed.append(request)
            body = json.dumps({"intent": self.route, "reason": "scripted"})
            return reply(text(body), model="claude-haiku-5-5", input_tokens=20, output_tokens=5)
        self.requests.append({**request, "messages": list(request["messages"])})
        if not self.replies:
            raise AssertionError("the fake model has no more replies")
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        message: SimpleNamespace = item
        return message

    def _stream(self, **request: Any) -> _Stream:
        # Copy the history: the caller keeps appending to the same list.
        self.requests.append({**request, "messages": list(request["messages"])})
        if not self.replies:
            raise AssertionError("the fake model has no more replies")
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return _Stream(item)
