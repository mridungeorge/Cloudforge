"""Pydantic models for the Architecture IR (brief section 4).

These check document shape only. Rules that need the catalog live in ``validate.py``.
"""

import json
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    StringConstraints,
    WithJsonSchema,
    model_validator,
)

INTERNET = "internet"
"""Reserved edge source meaning "a client on the public internet". Never a node id."""

Id = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]*$", max_length=63)]
Text = Annotated[str, Field(min_length=1, max_length=200)]
Count = Annotated[int, Field(ge=0)]

Money = Annotated[
    Decimal,
    Field(ge=0, max_digits=12, decimal_places=2),
    PlainSerializer(float, return_type=float, when_used="json"),
    WithJsonSchema({"type": "number", "minimum": 0}),
]


def _unique(values: list[Any]) -> list[Any]:
    if len(values) != len(set(values)):
        raise ValueError("entries must be unique")
    return values


# Size bounds on free-form parts of a stored design. Checked by validators rather than schema
# keywords, so the published JSON schema does not change.
MAP_KEYS = 50
MAP_CHARS = 4000
LIST_ITEMS = 20
DOCUMENT_CHARS = 4_000_000


def _small_map(value: dict[str, Any]) -> dict[str, Any]:
    if len(value) > MAP_KEYS:
        raise ValueError(f"at most {MAP_KEYS} entries")
    if len(json.dumps(value, default=str)) > MAP_CHARS:
        raise ValueError(f"at most {MAP_CHARS} characters of JSON")
    return value


def _short_list(values: list[Any]) -> list[Any]:
    if len(values) > LIST_ITEMS:
        raise ValueError(f"at most {LIST_ITEMS} entries")
    return values


JsonMap = Annotated[dict[str, Any], AfterValidator(_small_map)]


PriorityProfile = Literal[
    "availability_first",
    "recovery_first",
    "security_first",
    "cost_first",
    "performance_first",
    "simplicity_first",
]


class _Model(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        allow_inf_nan=False,
        validate_by_alias=True,
        validate_by_name=True,
        serialize_by_alias=True,
    )


class Project(_Model):
    name: Text
    environment: Id
    owner: Text


class Requirements(_Model):
    """Everything is optional: the interview fills this in over several turns."""

    workload_type: Literal["web", "web_api", "batch", "data_pipeline", "internal_tool"] | None = (
        None
    )
    users_peak_concurrent: Count | None = None
    requests_per_second_peak: Count | None = None
    data_size_gb: Count | None = None
    availability_target_pct: Annotated[float, Field(gt=0, lt=100)] | None = None
    rto_minutes: Count | None = None
    rpo_minutes: Count | None = None
    data_classification: Literal["public", "internal", "confidential", "restricted"] | None = None
    compliance: Annotated[list[Id], AfterValidator(_short_list)] = Field(default_factory=list)
    data_residency: Text | None = None
    budget_monthly_usd: Money | None = None
    team_ops_maturity: Literal["solo", "small_team", "platform_team"] | None = None
    priorities: Annotated[list[PriorityProfile], Field(max_length=3), AfterValidator(_unique)] = (
        Field(default_factory=list)
    )


class Placement(_Model):
    primary_region: Id
    zones: Annotated[int, Field(ge=1, le=3)] = 2
    dr_region: Id | None = None
    dr_strategy: Literal["backup_restore", "pilot_light", "warm_standby", "active_active"] = (
        "backup_restore"
    )


class Overrides(_Model):
    aws: JsonMap = Field(default_factory=dict)
    azure: JsonMap = Field(default_factory=dict)
    gcp: JsonMap = Field(default_factory=dict)


class Node(_Model):
    id: Id
    kind: Id
    name: Text
    parent: Id | None = None
    props: JsonMap = Field(default_factory=dict)
    usage: JsonMap = Field(default_factory=dict)
    overrides: Overrides = Field(default_factory=Overrides)


class Edge(_Model):
    from_: Id = Field(alias="from")
    to: Id
    protocol: Literal["https", "http", "tcp", "udp", "grpc"]
    port: Annotated[int, Field(ge=1, le=65535)]
    exposure: Literal["public", "private"] = "private"
    data_gb_month: Annotated[float, Field(ge=0)] | None = None


class Decision(_Model):
    id: Id
    topic: Text
    choice: Text
    why: Annotated[str, Field(min_length=1, max_length=2000)]
    alternatives: Annotated[list[Text], AfterValidator(_short_list)] = Field(default_factory=list)


# A Checkov or Trivy check id, and why this design accepts it (brief section 12).
_CHECK = r"^(CKV2?_[A-Z]+_[0-9]+|(AVD-)?(AWS|AZU|GCP)-[0-9]+)$"
CheckId = Annotated[str, Field(pattern=_CHECK, max_length=40)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=500)]


class Suppression(_Model):
    check: CheckId
    reason: Reason


class ExtraEnvironment(_Model):
    """Another environment of the same design, beside ``project.environment``."""

    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9]{1,9}$")]
    size: Literal["same", "small"] = "small"
    """small: one copy of each scaled part and no standby in a second zone."""


class ArchitectureIR(_Model):
    schema_version: Literal["1.0"]
    project: Project
    requirements: Requirements = Field(default_factory=Requirements)
    placement: Placement
    nodes: list[Node] = Field(default_factory=list, max_length=1000)
    edges: list[Edge] = Field(default_factory=list, max_length=5000)
    decisions: list[Decision] = Field(default_factory=list, max_length=500)
    suppressions: list[Suppression] = Field(default_factory=list, max_length=50)
    environments: list[ExtraEnvironment] = Field(default_factory=list, max_length=4)
    landing_zone: bool = False

    @model_validator(mode="after")
    def _not_too_large(self) -> Self:
        if len(self.model_dump_json()) > DOCUMENT_CHARS:
            raise ValueError(f"the design is too large: at most {DOCUMENT_CHARS} characters")
        return self
