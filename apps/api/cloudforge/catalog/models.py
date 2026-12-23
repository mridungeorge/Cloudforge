"""Shape of the catalog files. Their JSON Schemas are generated from these models."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

NEUTRAL_KINDS = frozenset(
    [
        "network",
        "subnet_tier",
        "nat_egress",
        "firewall_rules",
        "dns_zone",
        "cdn",
        "waf",
        "load_balancer_http",
        "api_gateway",
        "vm_group",
        "vm_single",
        "container_service",
        "kubernetes",
        "function",
        "static_site",
        "object_storage",
        "sql_database",
        "nosql_database",
        "cache",
        "queue",
        "pubsub_topic",
        "secrets",
        "kms_key",
        "workload_identity",
        "observability",
        "backup_policy",
        "container_registry",
        "data_warehouse",
        "ai_model",
        "event_bus",
        "shared_files",
        "vpn_connection",
        "workflow",
        "search_index",
        "event_stream",
        "user_directory",
        "provider_service",
    ]
)

PROVIDER_SERVICE = "provider_service"
"""Any other service from a provider's own list. It is drawn, connected and documented, but the
engines have no price, SLA figure or Terraform for it, and every one of them says so."""

Scalar = bool | int | float | str


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class FieldSpec(_Entry):
    type: Literal["integer", "number", "string", "boolean", "cidr"]
    default: Scalar
    min: float | None = None
    max: float | None = None
    enum: list[str] | None = None
    # A regular expression that a string must match in full, for values written into exports.
    pattern: str | None = None
    description: str | None = None


class CloudMapping(_Entry):
    service: str
    terraform_template: str
    provider: Literal["aws", "azurerm", "google"]
    sla_key: str | None = None
    docs_url: str


class Clouds(_Entry):
    aws: CloudMapping
    azure: CloudMapping
    gcp: CloudMapping


class KindEntry(_Entry):
    kind: str
    title: str
    group: Literal[
        "network", "edge", "compute", "data", "messaging", "security", "operations", "other"
    ]
    props: dict[str, FieldSpec] = Field(default_factory=dict)
    usage: dict[str, FieldSpec] = Field(default_factory=dict)
    ordered: list[list[str]] = Field(default_factory=list)
    """Pairs of props where the first must not exceed the second."""
    allow_root: bool = False
    allowed_parents: list[str] = Field(default_factory=list)
    connects_to: list[str] = Field(default_factory=list)
    accepts_public: bool = False
    clouds: Clouds
    notes: str | None = None


class Region(_Entry):
    title: str
    aws: str
    azure: str
    gcp: str
    # Whether price books are kept for this region; price sync refreshes only these. A region
    # without books still designs, validates and generates; its estimate says it has no prices.
    priced: bool = False
    # Clouds with no availability zones in this region (Microsoft's region list, December 2026).
    no_zones: list[Literal["aws", "azure", "gcp"]] = []


class RegionsFile(_Entry):
    regions: dict[str, Region]


def kind_json_schema() -> dict[str, Any]:
    return KindEntry.model_json_schema()


def regions_json_schema() -> dict[str, Any]:
    return RegionsFile.model_json_schema()
