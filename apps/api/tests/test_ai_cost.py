"""AI cost engine against hand calculation (AFR-05, ANFR-01, ANFR-02)."""

import copy
from decimal import Decimal
from typing import Any

import pytest
from cloudforge.ai.catalog import AiCatalog, load_ai_catalog
from cloudforge.ai.cost import estimate
from cloudforge.ai.graph import Design
from cloudforge.ai.lenses import load_lens
from cloudforge.ai.models import LENSES, AiIR

from .conftest import ROOT, read_fixture


@pytest.fixture(scope="module")
def ai_catalog() -> AiCatalog:
    return load_ai_catalog(ROOT / "packages" / "catalog")


@pytest.fixture
def rag() -> dict[str, Any]:
    return copy.deepcopy(read_fixture("ai/rag_chatbot.json"))


def run(document: dict[str, Any], catalog: AiCatalog, lens: str = "direct") -> Any:
    design = Design(AiIR.model_validate(document), catalog)
    return estimate(design, load_lens(catalog, lens))  # type: ignore[arg-type]


def test_every_lens_loads_with_sourced_rows(ai_catalog: AiCatalog) -> None:
    for lens in LENSES:
        data = load_lens(ai_catalog, lens)
        assert data.info.checked and set(data.models.tiers) == {"fast", "balanced", "strongest"}
        for model in data.models.chat:
            assert model.source_url.startswith("https://") and model.quote
        for row in data.sla.rows.values():
            assert row.source_url.startswith("https://") and row.quote
        assert set(data.info.services) <= set(ai_catalog.kinds)


def test_chat_model_matches_hand_calculation(rag: dict[str, Any], ai_catalog: AiCatalog) -> None:
    """20,000 requests a day x 730/24 days = 608,333.33 requests a month on the balanced tier.

    Sonnet 5.5 list prices: $2 input, $0.10 cache read, $10 output per million tokens.
    input   6,000 x 0.8 x 608,333.33 = 2,920.000 M x 2    = 5,840.00
    cached  6,000 x 0.2 x 608,333.33 =   730.000 M x 0.10 =    73.00
    output    400       x 608,333.33 =   243.333 M x 10   = 2,433.33
    """
    found = run(rag, ai_catalog)
    priced = {line.label: line for line in found.lines if line.monthly_usd is not None}
    assert priced["Answer model (Claude Sonnet 5.5): input"].monthly_usd == Decimal("5840.00")
    assert priced["Answer model (Claude Sonnet 5.5): cached input"].monthly_usd == Decimal("73.00")
    assert priced["Answer model (Claude Sonnet 5.5): output"].monthly_usd == Decimal("2433.33")
    assert found.monthly_usd == Decimal("8346.33")
    assert found.per_1000_requests_usd == Decimal("13.72")
    assert found.low_usd == Decimal("4173.17") and found.high_usd == Decimal("16692.67")
    for line in priced.values():
        assert line.source_url and line.checked


def test_a_missing_price_is_reported_never_guessed(
    rag: dict[str, Any], ai_catalog: AiCatalog
) -> None:
    found = run(rag, ai_catalog)
    assert not found.complete
    missing = {line.node_id: line for line in found.lines if line.monthly_usd is None}
    assert set(missing) == {"embed", "vectors", "rank"}
    assert all(line.unit_usd is None and line.note for line in missing.values())

    on_aws = run(rag, ai_catalog, "aws")  # Bedrock's page showed no Claude prices
    assert on_aws.monthly_usd == 0 and "answer" in {line.node_id for line in on_aws.lines}
    assert not on_aws.complete


def test_tier_batch_and_caching_change_the_price(
    rag: dict[str, Any], ai_catalog: AiCatalog
) -> None:
    answer = rag["nodes"][7]
    answer["props"] |= {"tier": "strongest", "prompt_caching": False}
    # Opus 5.5: 3,650 M input x 4 + 243.333 M output x 20
    assert run(rag, ai_catalog).monthly_usd == Decimal("14600.00") + Decimal("4866.67")
    answer["props"]["batch"] = True  # half price both ways
    assert run(rag, ai_catalog).monthly_usd == Decimal("7300.00") + Decimal("2433.33")


def test_long_prompts_use_the_long_prompt_price(rag: dict[str, Any], ai_catalog: AiCatalog) -> None:
    answer = rag["nodes"][7]
    answer["props"] |= {"tier": "fast", "prompt_caching": False}
    answer["usage"] |= {"input_tokens_per_call": 120000, "output_tokens_per_call": 0}
    rag["requirements"]["requests_per_day"] = 24  # 730 requests a month, 87.6 M tokens
    assert run(rag, ai_catalog).monthly_usd == Decimal("43.80")  # at $0.50, not $0.10


def test_embeddings_are_priced_where_the_platform_publishes_one(
    rag: dict[str, Any], ai_catalog: AiCatalog
) -> None:
    """Azure text-embedding-3-large at $0.13 per million tokens.

    queries 30 x 608,333.33 = 18.25 M; ingestion 40,000 x 2,000 = 80 M; 98.25 M x 0.13 = 12.77
    """
    found = run(rag, ai_catalog, "azure")
    line = next(line for line in found.lines if line.node_id == "embed")
    assert line.monthly_usd == Decimal("12.77")


def test_no_request_volume_is_said_plainly(rag: dict[str, Any], ai_catalog: AiCatalog) -> None:
    del rag["requirements"]["requests_per_day"]
    found = run(rag, ai_catalog)
    assert found.per_request_usd is None and not found.complete
    assert "Requests per day is not set" in found.assumptions[0]
