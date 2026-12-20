"""One client class in front of the model provider. Swap the provider here and nowhere else.

``StubClient`` answers without a network, for the wiring tests and offline evals.
``AnthropicClient`` calls Claude with the official SDK on the platform config/models.yaml names.
"""

import importlib
import os
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.design import ModelSettings, Node


class ModelError(Exception):
    """The model call failed or was declined. The pipeline tries the design's fallback model."""


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass
class Reply:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    # What to append to the conversation as the assistant turn.
    content: Any = None


class ModelClient(Protocol):
    def complete(
        self,
        node: Node,
        settings: ModelSettings,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> Reply: ...


def last_user_text(messages: list[dict[str, Any]]) -> str:
    for message in reversed(messages):
        if message["role"] == "user" and isinstance(message["content"], str):
            text: str = message["content"]
            return text
    return ""


class StubClient:
    """Deterministic replies. A message containing ``call:<tool>`` makes one tool call;
    ``loop:<tool>`` calls it every turn, which is how the tests reach the step limit."""

    def __init__(self) -> None:
        self.calls = 0

    def complete(
        self,
        node: Node,
        settings: ModelSettings,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> Reply:
        self.calls += 1
        text = last_user_text(messages)
        offered = {t["name"] for t in tools}
        answered = any(m["role"] == "user" and not isinstance(m["content"], str) for m in messages)
        wanted = re.search(r"\b(call|loop):([A-Za-z0-9_-]+)", text)
        if wanted and wanted[2] in offered and (wanted[1] == "loop" or not answered):
            call = ToolCall(f"stub_{self.calls}", wanted[2], {})
            content = [{"type": "tool_use", "id": call.id, "name": call.name, "input": {}}]
            return Reply("", [call], len(text) // 4, 1, content)
        reply = f"[stub {node.id}] {text[:80]}"
        return Reply(reply, [], len(text) // 4, len(reply) // 4, reply)


class AnthropicClient:
    """Claude through the official SDK. Credentials come from the environment, never a file."""

    def __init__(self, lens: str) -> None:
        self.lens = lens
        self.sdk: Any = importlib.import_module("anthropic")
        self.clients: dict[int, Any] = {}

    def _client(self, node: Node) -> Any:
        retries = int(node.props["max_retries"])
        if retries not in self.clients:
            options: dict[str, Any] = {
                "max_retries": retries,
                "timeout": float(node.props["timeout_s"]),
            }
            if base_url := os.environ.get("APP_MODEL_BASE_URL"):  # the lab's stub server
                self.clients[retries] = self.sdk.Anthropic(base_url=base_url, **options)
            elif self.lens == "aws":
                self.clients[retries] = self.sdk.AnthropicBedrockMantle(
                    aws_region=os.environ["AWS_REGION"], **options
                )
            elif self.lens == "gcp":
                self.clients[retries] = self.sdk.AnthropicVertex(
                    project_id=os.environ["ANTHROPIC_VERTEX_PROJECT_ID"],
                    region=os.environ.get("CLOUD_ML_REGION", "global"),
                    **options,
                )
            elif self.lens == "azure":
                self.clients[retries] = self.sdk.AnthropicFoundry(
                    api_key=os.environ["ANTHROPIC_FOUNDRY_API_KEY"],
                    resource=os.environ["ANTHROPIC_FOUNDRY_RESOURCE"],
                    **options,
                )
            else:
                self.clients[retries] = self.sdk.Anthropic(**options)
        return self.clients[retries]

    def complete(
        self,
        node: Node,
        settings: ModelSettings,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> Reply:
        if settings.model is None:
            raise ModelError(f"{node.id}: config/models.yaml names no model for this platform")
        request: dict[str, Any] = {
            "model": settings.model,
            "max_tokens": int(node.props["max_output_tokens"]),
            "messages": messages,
        }
        if system:
            request["system"] = system
        if tools:
            request["tools"] = tools
        if node.props["prompt_caching"]:
            request["cache_control"] = {"type": "ephemeral"}
        try:
            response = self._client(node).messages.create(**request)
        except self.sdk.APIConnectionError as error:
            raise ModelError(f"{node.id}: could not reach the model") from error
        except self.sdk.APIStatusError as error:
            raise ModelError(f"{node.id}: the model returned {error.status_code}") from error
        if response.stop_reason == "refusal":
            raise ModelError(f"{node.id}: the model declined the request")
        text = "".join(block.text for block in response.content if block.type == "text")
        calls = [
            ToolCall(block.id, block.name, dict(block.input))
            for block in response.content
            if block.type == "tool_use"
        ]
        usage = response.usage
        return Reply(text, calls, usage.input_tokens, usage.output_tokens, response.content)


def make_client(lens: str) -> ModelClient:
    """APP_MODEL=stub (the default) needs no credentials; APP_MODEL=live calls the provider."""
    if os.environ.get("APP_MODEL", "stub") == "live":
        return AnthropicClient(lens)
    return StubClient()
