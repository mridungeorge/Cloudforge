"""Pydantic models for the AI IR (AI brief section 4).

These check document shape only. Rules that need the catalog live in ``validate.py``.
"""

from typing import Annotated, Any, Literal

from pydantic import AfterValidator, Field

from cloudforge.ir.models import Count, Decision, Id, Money, Project, Text, _Model, _unique

USER = "user"
"""Reserved edge source meaning "a person or system calling in". Never a node id."""

Lens = Literal["direct", "aws", "azure", "gcp"]
LENSES: tuple[Lens, ...] = ("direct", "aws", "azure", "gcp")

AiPriority = Literal[
    "quality_first",
    "safety_first",
    "privacy_first",
    "cost_first",
    "latency_first",
    "simplicity_first",
]
Carries = Literal[
    "request", "context", "tool_call", "documents", "audio", "fallback", "evaluates", "traces"
]
# What a request waits for. The other edges describe background work or supervision.
CALLS: frozenset[str] = frozenset({"request", "context", "tool_call", "audio"})
Share = Annotated[float, Field(ge=0, le=1)]


class AiRequirements(_Model):
    """Everything is optional: the interview fills this in over several turns."""

    use_case: (
        Literal[
            "question_answering",
            "assistant",
            "extraction",
            "classification",
            "summarisation",
            "coding",
            "voice",
            "research",
        ]
        | None
    ) = None
    interaction: Literal["chat", "request", "batch", "voice", "background"] | None = None
    modalities: Annotated[
        list[Literal["text", "image", "document", "audio"]], AfterValidator(_unique)
    ] = Field(default_factory=list)
    autonomy: Literal["answer_only", "suggest", "act_with_approval", "act_autonomously"] | None = (
        None
    )
    requests_per_day: Count | None = None
    peak_requests_per_second: Annotated[float, Field(ge=0)] | None = None
    corpus_documents: Count | None = None
    corpus_refresh: Literal["static", "monthly", "weekly", "daily", "hourly", "live"] | None = None
    latency_first_token_ms_p95: Count | None = None
    latency_total_ms_p95: Count | None = None
    quality_metric: Text | None = None
    quality_target: Share | None = None
    availability_target_pct: Annotated[float, Field(gt=0, lt=100)] | None = None
    data_classification: Literal["public", "internal", "confidential", "restricted"] | None = None
    personal_data: bool | None = None
    untrusted_input: bool | None = None
    data_residency: Text | None = None
    compliance: list[Id] = Field(default_factory=list)
    budget_monthly_usd: Money | None = None
    team_ai_maturity: Literal["solo", "small_team", "platform_team"] | None = None
    priorities: Annotated[list[AiPriority], Field(max_length=3), AfterValidator(_unique)] = Field(
        default_factory=list
    )


class AiPlacement(_Model):
    hosting: Literal["provider_api", "cloud_platform", "self_hosted"] = "provider_api"
    primary_region: Id
    fallback_region: Id | None = None
    hosting_project: Annotated[str, Field(pattern=r"^[0-9a-f-]{32,36}$")] | None = None
    """The cloud design that hosts this one (AI brief section 11)."""


class Latency(_Model):
    """A stated time for one component, with where the figure came from."""

    first_token_ms: Count | None = None
    tokens_per_second: Annotated[float, Field(gt=0)] | None = None
    total_ms: Count | None = None
    source: Literal["provider_docs", "measured", "lab", "assumed"]
    note: Text | None = None


class AiOverrides(_Model):
    direct: dict[str, Any] = Field(default_factory=dict)
    aws: dict[str, Any] = Field(default_factory=dict)
    azure: dict[str, Any] = Field(default_factory=dict)
    gcp: dict[str, Any] = Field(default_factory=dict)


class AiNode(_Model):
    id: Id
    kind: Id
    name: Text
    props: dict[str, Any] = Field(default_factory=dict)
    usage: dict[str, Any] = Field(default_factory=dict)
    latency: Latency | None = None
    overrides: AiOverrides = Field(default_factory=AiOverrides)


class AiEdge(_Model):
    from_: Id = Field(alias="from")
    to: Id
    carries: Carries = "request"
    tokens_per_request: Count | None = None


class AiIR(_Model):
    schema_version: Literal["1.0"]
    domain: Literal["ai"]
    project: Project
    requirements: AiRequirements = Field(default_factory=AiRequirements)
    placement: AiPlacement
    nodes: list[AiNode] = Field(default_factory=list, max_length=500)
    edges: list[AiEdge] = Field(default_factory=list, max_length=2500)
    decisions: list[Decision] = Field(default_factory=list, max_length=500)
