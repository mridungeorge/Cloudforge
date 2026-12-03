"""Typed view of config/llm.yaml."""

import os
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from cloudforge.deps import ROOT

TaskName = Literal[
    "architect_turn",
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
    tool_set: Literal["architect", "read_only", "none"] | None = None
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


class LLMConfig(_Model):
    provider: Literal["anthropic"]
    defaults: Defaults
    tasks: dict[TaskName, Task]
    budgets: Budgets
    prices: dict[str, Price]


@lru_cache
def load_config(path: Path | None = None) -> LLMConfig:
    path = path or Path(os.environ.get("CLOUDFORGE_LLM_CONFIG", ROOT / "config" / "llm.yaml"))
    return LLMConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
