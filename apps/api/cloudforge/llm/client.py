"""The only code that calls a model. Settings come from config/llm.yaml, never from callers."""

import json
import logging
import os
import random
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import anthropic
import httpx2 as httpx

from cloudforge.llm.config import (
    LLMConfig,
    Price,
    Provider,
    ProviderName,
    Retries,
    Task,
    TaskName,
    load_config,
)

log = logging.getLogger(__name__)
REFUSAL_FALLBACK_BETA = "server-side-fallback-2026-07-01"
MILLION = Decimal(1_000_000)
# How long a model that just failed is passed over when there is a fallback. A busy one comes back
# sooner: its answers are better than the fallback's, and asking it again costs seconds.
REST_S = 60.0
BUSY_REST_S = 15.0
_OVERLOAD = {429, 500, 502, 503, 504, 529}
_RETIRED = {404, 410}  # the provider no longer serves this model


class LLMError(Exception):
    """A failed call. ``code`` is unavailable, auth, refusal, max_tokens or bad_request."""

    def __init__(self, code: str, message: str, cost_usd: Decimal = Decimal(0)) -> None:
        super().__init__(message)
        self.code = code
        self.cost_usd = cost_usd


@dataclass
class Turn:
    content: list[Any]
    stop_reason: str
    model: str
    used_fallback: bool
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: Decimal
    first_token_ms: int | None
    total_ms: int
    retries: int = 0  # attempts the SDK retried before this answer


# The SDK numbers each attempt in the x-stainless-retry-count request header; the highest seen
# during one call is that call's retry count.
_retries: ContextVar[int] = ContextVar("llm_retries", default=0)


def count_retries(request: Any) -> None:
    taken = request.headers.get("x-stainless-retry-count", "0")
    if taken.isdigit() and int(taken) > _retries.get():
        _retries.set(int(taken))


def note_retry(attempt: int) -> None:
    """For providers whose client retries without the SDK's header."""
    if attempt > _retries.get():
        _retries.set(attempt)


def backoff(attempt: int, retry_after: str | None = None) -> float:
    """Exponential backoff with jitter, or the server's Retry-After when it gives a short one."""
    if retry_after and retry_after.replace(".", "", 1).isdigit() and float(retry_after) <= 60:
        return float(retry_after)
    return float(min(8.0, 0.5 * 2**attempt) * random.uniform(0.5, 1.0))


class RetryTransport(httpx.BaseTransport):
    """Retries exactly the statuses config/llm.yaml lists, with exponential backoff and jitter
    (brief section 17). The SDK's own retries are off, so this list is the only one that applies.
    A status is known before a streamed body is read, so a stream is retried before any text."""

    def __init__(
        self,
        retries: Retries,
        inner: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.inner = inner or httpx.HTTPTransport()
        self.on_status = set(retries.on_status)
        self.most = retries.max
        self.sleep = sleep

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        attempt = 0
        while True:
            response = self.inner.handle_request(request)
            if response.status_code not in self.on_status or attempt >= self.most:
                return response
            wait = backoff(attempt, response.headers.get("retry-after"))
            response.close()
            attempt += 1
            note_retry(attempt)
            self.sleep(wait)

    def close(self) -> None:
        self.inner.close()


def choose_provider(config: LLMConfig) -> ProviderName:
    """CLOUDFORGE_LLM_PROVIDER wins; ``auto`` prefers Anthropic credentials, then NVIDIA's key."""
    name = os.environ.get("CLOUDFORGE_LLM_PROVIDER") or config.provider
    if name == "auto":
        if _anthropic_credentials():
            return "anthropic"
        nvidia = config.providers.get("nvidia")
        return "nvidia" if nvidia and os.environ.get(nvidia.api_key_env) else "anthropic"
    if name != "anthropic" and name not in config.providers:
        raise ValueError(f"unknown model provider: {name}")
    return name  # type: ignore[return-value]


def credentials_available() -> bool:
    """Whether the chosen provider has a key. It does not check validity."""
    config = load_config()
    provider = choose_provider(config)
    if provider != "anthropic":
        return bool(os.environ.get(config.providers[provider].api_key_env))
    return _anthropic_credentials()


def data_notice() -> str:
    """What people are told, where they type, about who receives their text. NVIDIA's API Trial
    Terms of Service (19 September 2025): 2.6(a) and 4.3 bar confidential and personal data,
    and 3.3 lets NVIDIA use content to improve its products, including AI models."""
    config = load_config()
    name = choose_provider(config)
    care = "Do not enter personal or confidential information."
    if name == "anthropic":
        return f"Your text and this design are sent to Anthropic's AI service. {care}"
    if os.environ.get(config.providers[name].base_url_env or ""):  # a licensed endpoint instead
        return f"Your text and this design are sent to an AI service chosen by this site. {care}"
    return (
        "Your text and this design are sent to NVIDIA's trial AI service, and NVIDIA may use "
        f"them to improve its products, including AI models. {care}"
    )


def _anthropic_credentials() -> bool:
    if any(os.environ.get(k) for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")):
        return True
    if os.environ.get("ANTHROPIC_PROFILE"):
        return True
    appdata = os.environ.get("APPDATA")
    roots = [Path.home() / ".config" / "anthropic"]
    if appdata:
        roots.append(Path(appdata) / "Anthropic")
    return any((root / "credentials").is_dir() for root in roots)


class LLMClient:
    def __init__(
        self, config: LLMConfig, client: Any = None, provider: ProviderName | None = None
    ) -> None:
        # An injected client is an Anthropic SDK (or a fake of one) unless said otherwise.
        self.provider: ProviderName = provider or (
            "anthropic" if client is not None else choose_provider(config)
        )
        self.provider_settings: Provider | None = (
            None if self.provider == "anthropic" else config.providers[self.provider]
        )
        self.config = config.for_provider(self.provider)
        self._client = client
        self._resting: dict[str, float] = {}  # model -> when it may be tried again

    @property
    def client(self) -> Any:
        if self._client is None and self.provider_settings is not None:
            from cloudforge.llm.compat import CompatClient

            self._client = CompatClient(self.config, self.provider_settings)
        if self._client is None:
            defaults = self.config.defaults
            self._client = anthropic.Anthropic(
                http_client=anthropic.DefaultHttpxClient(
                    transport=RetryTransport(defaults.retries),
                    event_hooks={"request": [count_retries]},
                ),
                max_retries=0,
                timeout=anthropic.Timeout(
                    defaults.timeouts.total_s, connect=defaults.timeouts.connect_s
                ),
            )
        return self._client

    def verify_models(self) -> list[str]:
        """Confirm every configured model id exists and read its capabilities (brief section 17).
        A task whose max_tokens, effort or output schema its model cannot honour is an error;
        a deprecated model is a warning, returned for the caller to log."""
        wanted = {t.model for t in self.config.tasks.values()}
        wanted |= {t.fallback_model for t in self.config.tasks.values() if t.fallback_model}
        self.models = {model: self.client.models.retrieve(model) for model in sorted(wanted)}
        problems: list[str] = []
        warnings: list[str] = []
        for name, task in self.config.tasks.items():
            for model in filter(None, (task.model, task.fallback_model)):
                info = self.models[model]
                limit = getattr(info, "max_tokens", None)
                if isinstance(limit, int) and task.max_tokens > limit:
                    problems.append(
                        f"{name}: max_tokens {task.max_tokens} is over {model}'s {limit}"
                    )
                if getattr(info, "lifecycle", None) == "deprecated":
                    retires = getattr(info, "retires_at", None) or "a date not yet given"
                    warnings.append(f"{name}: {model} is deprecated and retires {retires}")
                caps = getattr(info, "capabilities", None)
                if caps is None:  # an OpenAI-compatible endpoint does not describe its models
                    continue
                effort = getattr(caps, "effort", None)
                if task.effort and effort is not None:
                    level = getattr(effort, task.effort, None)
                    if not effort.supported or (level is not None and not level.supported):
                        problems.append(f"{name}: {model} does not take effort {task.effort}")
                schema = getattr(caps, "structured_outputs", None)
                if task.output_schema and schema is not None and not schema.supported:
                    problems.append(f"{name}: {model} has no structured outputs")
        if problems:
            raise LLMError("bad_request", "; ".join(problems))
        return warnings

    def cost(self, model: str, usage: Any) -> Decimal:
        prices = self.config.prices
        price: Price = prices.get(model) or max(prices.values(), key=lambda p: p.output)
        return (
            price.input * (usage.input_tokens or 0)
            + price.output * (usage.output_tokens or 0)
            + price.cache_write * (usage.cache_creation_input_tokens or 0)
            + price.cache_read * (usage.cache_read_input_tokens or 0)
        ) / MILLION

    def turn(
        self,
        task: TaskName,
        *,
        system: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        on_text: Callable[[str], None],
    ) -> Turn:
        """One streamed model call. Tool execution stays with the caller."""
        settings = self.config.tasks[task]
        emitted = False

        def forward(delta: str) -> None:
            nonlocal emitted
            emitted = True
            on_text(delta)

        # Never mix two models' text in one reply: once some was sent, no other model is asked.
        return self._answer(
            settings,
            lambda model: self._call(settings, model, system, tools, messages, forward),
            may_switch=lambda: not emitted,
        )

    def _answer(
        self, settings: Task, ask: Callable[[str], Turn], may_switch: Callable[[], bool]
    ) -> Turn:
        """Ask the task's model, then its fallback if the first is busy, silent or withdrawn. A
        model that just failed is asked last for a while, so one turn does not wait for it at
        every step."""
        order = [m for m in (settings.model, settings.fallback_model) if m]
        if time.monotonic() < self._resting.get(settings.model, 0):
            order.reverse()
        for model in order:
            try:
                result = ask(model)
            except anthropic.APIError as error:
                if _try_another(error):
                    busy = isinstance(error, anthropic.RateLimitError)
                    self._resting[model] = time.monotonic() + (BUSY_REST_S if busy else REST_S)
                    if model != order[-1] and may_switch():
                        continue
                raise _translate(error) from error
            except TypeError as error:
                # The SDK raises TypeError when it finds no credentials at all.
                if "authentication" not in str(error):
                    raise
                raise LLMError("auth", "no Anthropic credentials are configured") from error
            result.used_fallback = result.used_fallback or model != settings.model
            return result
        raise AssertionError("every task has a model")

    def _call(
        self,
        settings: Task,
        model: str,
        system: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        on_text: Callable[[str], None],
    ) -> Turn:
        request: dict[str, Any] = {
            "model": model,
            "max_tokens": settings.max_tokens,
            "system": system,
            "messages": messages,
            "cache_control": {"type": "ephemeral"},
        }
        if tools:
            request["tools"] = tools
            request["tool_choice"] = {"type": settings.tool_choice}
        if settings.effort:
            request["output_config"] = {"effort": settings.effort}
        stream = self.client.messages.stream
        if settings.refusal_fallbacks and model == settings.model:
            stream = self.client.beta.messages.stream
            request["betas"] = [REFUSAL_FALLBACK_BETA]
            request["fallbacks"] = settings.refusal_fallbacks

        started = time.monotonic()
        first: int | None = None
        _retries.set(0)
        with stream(**request) as events:
            for delta in events.text_stream:
                if first is None:
                    first = int((time.monotonic() - started) * 1000)
                on_text(delta)
            message = events.get_final_message()

        usage = message.usage
        cost = self.cost(message.model, usage)
        if message.stop_reason == "refusal":
            raise LLMError("refusal", "the model declined this request", cost)
        if message.stop_reason == "max_tokens":
            raise LLMError("max_tokens", "the reply was cut off at the token limit", cost)
        return Turn(
            content=list(message.content),
            stop_reason=message.stop_reason,
            model=message.model,
            used_fallback=any(getattr(b, "type", "") == "fallback" for b in message.content),
            input_tokens=usage.input_tokens or 0,
            output_tokens=usage.output_tokens or 0,
            cache_read_tokens=usage.cache_read_input_tokens or 0,
            cache_write_tokens=usage.cache_creation_input_tokens or 0,
            cost_usd=cost,
            first_token_ms=first,
            total_ms=int((time.monotonic() - started) * 1000),
            retries=_retries.get(),
        )

    def text(
        self, task: TaskName, *, system: list[dict[str, Any]], messages: list[dict[str, Any]]
    ) -> tuple[str, Turn]:
        """One call that returns prose. For tasks with no schema and no tools."""
        settings = self.config.tasks[task]
        if settings.output_schema is not None or settings.tool_set not in (None, "none"):
            raise ValueError(f"{task} is not a plain text task")
        request: dict[str, Any] = {
            "model": settings.model,
            "max_tokens": settings.max_tokens,
            "system": system,
            "messages": messages,
        }
        if settings.effort:
            request["output_config"] = {"effort": settings.effort}
        message, turn = self._create(settings, request)
        body = "".join(b.text for b in message.content if getattr(b, "type", "") == "text")
        return body, turn

    def structured(
        self,
        task: TaskName,
        *,
        system: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        schema: dict[str, Any],
    ) -> tuple[dict[str, Any], Turn]:
        """One call whose reply must match ``schema``. For tasks with a schema and no tools."""
        settings = self.config.tasks[task]
        if settings.output_schema is None or settings.tool_set not in (None, "none"):
            raise ValueError(f"{task} is not a structured task with no tools")
        request: dict[str, Any] = {
            "model": settings.model,
            "max_tokens": settings.max_tokens,
            "system": system,
            "messages": messages,
            "output_config": {"format": {"type": "json_schema", "schema": schema}},
        }
        if settings.effort:
            request["output_config"]["effort"] = settings.effort
        message, turn = self._create(settings, request)
        body = next((b.text for b in message.content if getattr(b, "type", "") == "text"), "")
        try:
            data = json.loads(body)
        except json.JSONDecodeError as error:
            raise LLMError("bad_request", "the reply was not valid JSON", turn.cost_usd) from error
        if not isinstance(data, dict):
            raise LLMError("bad_request", "the reply was not a JSON object", turn.cost_usd)
        return data, turn

    def _create(self, settings: Task, request: dict[str, Any]) -> tuple[Any, Turn]:
        """A non-streamed call; refusals and cut-off replies are failures, not data."""
        replies: list[Any] = []

        def ask(model: str) -> Turn:
            message, turn = self._create_with(request | {"model": model})
            replies.append(message)
            return turn

        turn = self._answer(settings, ask, may_switch=lambda: True)
        return replies[-1], turn

    def _create_with(self, request: dict[str, Any]) -> tuple[Any, Turn]:
        started = time.monotonic()
        _retries.set(0)
        message = self.client.messages.create(**request)
        usage = message.usage
        cost = self.cost(message.model, usage)
        if message.stop_reason == "refusal":
            raise LLMError("refusal", "the model declined this request", cost)
        if message.stop_reason == "max_tokens":
            raise LLMError("max_tokens", "the reply was cut off at the token limit", cost)
        total = int((time.monotonic() - started) * 1000)
        turn = Turn(
            content=list(message.content),
            stop_reason=message.stop_reason,
            model=message.model,
            used_fallback=False,
            input_tokens=usage.input_tokens or 0,
            output_tokens=usage.output_tokens or 0,
            cache_read_tokens=usage.cache_read_input_tokens or 0,
            cache_write_tokens=usage.cache_creation_input_tokens or 0,
            cost_usd=cost,
            first_token_ms=None,
            total_ms=total,
            retries=_retries.get(),
        )
        return message, turn


def _overloaded(error: anthropic.APIError) -> bool:
    if isinstance(error, anthropic.APIStatusError):
        return error.status_code in _OVERLOAD
    return isinstance(error, anthropic.APIConnectionError)


def _try_another(error: anthropic.APIError) -> bool:
    """Busy or withdrawn: another model may still answer."""
    retired = isinstance(error, anthropic.APIStatusError) and error.status_code in _RETIRED
    return retired or _overloaded(error)


def _translate(error: anthropic.APIError) -> LLMError:
    if isinstance(error, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return LLMError("auth", "the model provider rejected the credentials")
    if _overloaded(error):
        return LLMError("unavailable", "the model provider is not responding; try again shortly")
    # The provider's text can echo the request or account details: it stays in the server log.
    log.warning("model request failed: %s", error.message)
    return LLMError("bad_request", "the model request failed")
