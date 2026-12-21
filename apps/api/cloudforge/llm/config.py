"""Typed view of config/llm.yaml."""

import os
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from cloudforge.deps import ROOT

TaskName = Literal[
    "architect_turn",
    "ai_architect_turn",
    "deep_review",
    "intent_router",
    "requirements_extract",
    "design_critic",
    "blueprint_section",
    "research_extract",
    "eval_judge",
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Retries(_Model):
    max: int
    backoff: Literal["exponential_jitter"]
    on_status: list[int]


class Timeouts(_Model):
    connect_s: float
    total_s: float


class Defaults(_Model):
    retries: Retries
    timeouts: Timeouts
    temperature: None = None


class Task(_Model):
    model: str
    max_tokens: int
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None
    stream: bool = False
    tool_set: Literal["architect", "ai_architect", "read_only", "none"] | None = None
    tool_choice: Literal["auto"] = "auto"
    max_tool_rounds: int = 1
    fallback_model: str | None = None
    refusal_fallbacks: Literal["default"] | None = None
    output_schema: str | None = Field(default=None, alias="schema")
    concurrency: int | None = None


class Budgets(_Model):
    per_turn_usd: Decimal
    per_review_usd: Decimal
    per_project_month_usd: Decimal


class Price(_Model):
    input: Decimal
    output: Decimal
    cache_write: Decimal
    cache_read: Decimal


class ProviderTask(_Model):
    model: str
    fallback_model: str | None = None
    max_tool_rounds: int | None = None  # replaces the task's own when set


class Provider(_Model):
    """An OpenAI-compatible chat endpoint. Task settings other than the models are shared."""

    base_url: str
    base_url_env: str | None = None  # names a variable that points at a self-hosted endpoint
    api_key_env: str
    # Longest silence inside a streamed reply before the fallback model is asked instead.
    stream_silence_s: float | None = None
    no_reasoning: list[str] = []  # models asked to answer without a hidden reasoning pass
    tasks: dict[TaskName, ProviderTask]


ProviderName = Literal["anthropic", "nvidia"]


class LLMConfig(_Model):
    provider: Literal["auto"] | ProviderName
    defaults: Defaults
    tasks: dict[TaskName, Task]
    providers: dict[Literal["nvidia"], Provider] = {}
    budgets: Budgets
    prices: dict[str, Price]

    @model_validator(mode="after")
    def _every_task_has_a_model(self) -> "LLMConfig":
        for name, provider in self.providers.items():
            missing = set(self.tasks) - set(provider.tasks)
            if missing:
                raise ValueError(f"provider {name} has no model for {sorted(missing)}")
        return self

    def for_provider(self, name: ProviderName) -> "LLMConfig":
        """The same tasks with this provider's models. Refusal fallbacks are Anthropic's own."""
        if name == "anthropic":
            return self
        provider = self.providers[name]
        tasks = {
            task: settings.model_copy(
                update={
                    "model": provider.tasks[task].model,
                    "fallback_model": provider.tasks[task].fallback_model,
                    "refusal_fallbacks": None,
                    "max_tool_rounds": provider.tasks[task].max_tool_rounds
                    or settings.max_tool_rounds,
                }
            )
            for task, settings in self.tasks.items()
        }
        return self.model_copy(update={"tasks": tasks})


@lru_cache
def load_config(path: Path | None = None) -> LLMConfig:
    path = path or Path(os.environ.get("CLOUDFORGE_LLM_CONFIG", ROOT / "config" / "llm.yaml"))
    return LLMConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
