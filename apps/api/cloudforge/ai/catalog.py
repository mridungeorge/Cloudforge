"""Load the AI catalog: kinds, with a typed props and usage model for each."""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from cloudforge.ai.models import Lens
from cloudforge.catalog.loader import CatalogError, _field_model, _read_yaml
from cloudforge.catalog.models import FieldSpec, Region, RegionsFile, _Entry

Group = Literal["interface", "model", "knowledge", "agent", "safety", "platform", "quality",
                "operations"]  # fmt: skip
AI_KINDS = frozenset(
    [
        "api_endpoint",
        "voice_gateway",
        "chat_model",
        "embedding_model",
        "reranker",
        "speech_to_text",
        "text_to_speech",
        "fine_tune_job",
        "self_hosted_inference",
        "document_source",
        "ingestion_pipeline",
        "vector_index",
        "keyword_index",
        "retriever",
        "memory_store",
        "workflow",
        "agent_loop",
        "tool",
        "mcp_server",
        "human_approval",
        "code_sandbox",
        "input_guardrail",
        "output_guardrail",
        "ai_gateway",
        "eval_suite",
        "tracing",
    ]
)


class LensMapping(_Entry):
    """The service a lens uses for a kind. Written only from a page that was read."""

    service: str
    docs_url: str
    checked: str
    sla_key: str | None = None
    price_key: str | None = None
    note: str | None = None


class AiKindEntry(_Entry):
    kind: str
    title: str
    group: Group
    summary: str
    props: dict[str, FieldSpec] = Field(default_factory=dict)
    usage: dict[str, FieldSpec] = Field(default_factory=dict)
    ordered: list[list[str]] = Field(default_factory=list)
    connects_to: list[str] = Field(default_factory=list)
    accepts_user: bool = False
    on_request_path: bool = True
    """False for background and supervising parts, which a request does not wait for."""
    lenses: dict[Lens, LensMapping] = Field(default_factory=dict)
    lessons: list[str] = Field(default_factory=list)
    """Curriculum lessons as phase-lesson, for example 11-06."""
    notes: str | None = None


@dataclass(frozen=True)
class AiCatalog:
    root: Path
    version: str
    kinds: Mapping[str, AiKindEntry]
    regions: Mapping[str, Region]
    props_models: Mapping[str, type[BaseModel]]
    usage_models: Mapping[str, type[BaseModel]]

    def resolve_props(self, kind: str, given: Mapping[str, Any]) -> dict[str, Any]:
        """Apply defaults and check bounds. Raises pydantic.ValidationError."""
        return self.props_models[kind].model_validate(dict(given)).model_dump()

    def resolve_usage(self, kind: str, given: Mapping[str, Any]) -> dict[str, Any]:
        return self.usage_models[kind].model_validate(dict(given)).model_dump()


def _load_kind(path: Path) -> tuple[AiKindEntry, type[BaseModel], type[BaseModel]]:
    try:
        entry = AiKindEntry.model_validate(_read_yaml(path))
        if entry.kind != path.stem:
            raise ValueError(f"file name does not match kind '{entry.kind}'")
        if unknown := {entry.kind, *entry.connects_to} - AI_KINDS:
            raise ValueError(f"not an AI kind: {sorted(unknown)}")
        for pair in entry.ordered:
            if len(pair) != 2 or not set(pair) <= entry.props.keys():
                raise ValueError(f"ordered must name two props: {pair}")
        props = _field_model(f"ai_{entry.kind}_props", entry.props, entry.ordered)
        usage = _field_model(f"ai_{entry.kind}_usage", entry.usage, [])
        for model, specs in ((props, entry.props), (usage, entry.usage)):
            try:
                model.model_validate({key: spec.default for key, spec in specs.items()})
            except ValueError as error:
                raise ValueError(f"default breaks its own limits: {error}") from error
    except ValueError as error:
        raise CatalogError(f"{path.name}: {error}") from error
    return entry, props, usage


@lru_cache
def load_ai_catalog(root: Path) -> AiCatalog:
    """``root`` is the whole catalog folder; the AI files are under ``ai/``."""
    try:
        version = (root / "VERSION").read_text(encoding="utf-8").strip()
        regions = RegionsFile.model_validate(_read_yaml(root / "regions.yaml")).regions
    except (OSError, ValueError) as error:
        raise CatalogError(f"{root}: {error}") from error
    paths = sorted((root / "ai" / "kinds").glob("*.yaml"), key=lambda p: p.parts)
    loaded = [_load_kind(path) for path in paths]
    if missing := AI_KINDS - {entry.kind for entry, _, _ in loaded}:
        raise CatalogError(f"{root / 'ai'}: kinds missing: {sorted(missing)}")
    return AiCatalog(
        root=root / "ai",
        version=version,
        kinds={entry.kind: entry for entry, _, _ in loaded},
        regions=regions,
        props_models={entry.kind: props for entry, props, _ in loaded},
        usage_models={entry.kind: usage for entry, _, usage in loaded},
    )


def ai_kind_json_schema() -> dict[str, Any]:
    return AiKindEntry.model_json_schema()
