"""What each hosting lens offers: service names, models with prices, and SLA rows.

Every row was read from a provider page and carries its source (ANFR-01). A missing row is
reported as missing; nothing here falls back to a guess.
"""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from cloudforge.ai.catalog import AiCatalog
from cloudforge.ai.models import AiNode, Lens
from cloudforge.catalog.loader import CatalogError, _read_yaml


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Service(_Row):
    service: str | None = None
    docs_url: str | None = None
    note: str | None = None
    billed: bool = True


class LensInfo(_Row):
    lens: Lens
    title: str
    platform: str
    checked: str
    services: dict[str, Service]
    absent: dict[str, Service] = Field(default_factory=dict)


class Prices(_Row):
    """USD per million tokens."""

    input: Decimal | None = None
    output: Decimal | None = None
    cache_write: Decimal | None = None
    cache_read: Decimal | None = None
    batch_input: Decimal | None = None
    batch_output: Decimal | None = None


class LongPrompt(_Row):
    over_tokens: int
    prices: Prices


class ChatModel(_Row):
    id: str
    family: str
    title: str
    context_window: int
    max_output: int
    input_modalities: list[str]
    prices: Prices | None = None
    long_prompt: LongPrompt | None = None
    source_url: str
    price_url: str
    quote: str
    note: str | None = None


class EmbeddingModel(_Row):
    id: str
    title: str
    dimensions: int
    prices: Prices | None = None
    source_url: str
    price_url: str | None = None
    quote: str | None = None
    note: str | None = None


class ModelTable(_Row):
    lens: Lens
    checked: str
    tiers: dict[str, str]
    chat: list[ChatModel]
    embedding: list[EmbeddingModel]
    notes: list[str] = Field(default_factory=list)


class SlaRow(_Row):
    title: str
    pct: Decimal | None
    source_url: str
    quote: str
    checked: str
    note: str | None = None
    min_replicas: int | None = None


class SlaTable(_Row):
    lens: Lens
    rows: dict[str, SlaRow]


class LensData(BaseModel):
    info: LensInfo
    models: ModelTable
    sla: SlaTable

    def chat_model(self, node: AiNode, props: dict[str, Any]) -> ChatModel | None:
        """The model a chat node runs on this lens: a pinned id, else its tier's model."""
        wanted = getattr(node.overrides, self.info.lens).get("model") or self.models.tiers.get(
            props["tier"]
        )
        return next((m for m in self.models.chat if m.id == wanted), None)

    def embedding_model(self, node: AiNode) -> EmbeddingModel | None:
        wanted = getattr(node.overrides, self.info.lens).get("model")
        if wanted:
            return next((m for m in self.models.embedding if m.id == wanted), None)
        return self.models.embedding[0] if self.models.embedding else None

    def service(self, kind: str) -> Service | None:
        """The managed service for a kind, or None when it is your own code here."""
        return self.info.services.get(kind)


@lru_cache
def _load(root: Path, lens: Lens) -> LensData:
    try:
        data = LensData(
            info=LensInfo.model_validate(_read_yaml(root / "lenses" / f"{lens}.yaml")),
            models=ModelTable.model_validate(_read_yaml(root / "models" / f"{lens}.yaml")),
            sla=SlaTable.model_validate(_read_yaml(root / "sla" / f"{lens}.yaml")),
        )
    except ValueError as error:
        raise CatalogError(f"AI lens '{lens}': {error}") from error
    for tier, model_id in data.models.tiers.items():
        if model_id not in {m.id for m in data.models.chat}:
            raise CatalogError(f"AI lens '{lens}': tier {tier} names unknown model {model_id}")
    return data


def load_lens(catalog: AiCatalog, lens: Lens) -> LensData:
    return _load(catalog.root, lens)
