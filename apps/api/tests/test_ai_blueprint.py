"""The AI blueprint: ten sections and an Archify diagram source (AFR-15)."""

import json
from pathlib import Path

import pytest
from cloudforge.ai import blueprint
from cloudforge.ai.catalog import load_ai_catalog
from cloudforge.ai.graph import Design
from cloudforge.ai.lenses import load_lens
from cloudforge.ai.models import LENSES, AiIR, Lens
from cloudforge.deps import ROOT

from tests.test_archify import errors

CATALOG = load_ai_catalog(ROOT / "packages" / "catalog")
FIXTURES = Path(__file__).parent / "fixtures" / "ai"
DESIGNS = sorted(p.stem for p in FIXTURES.glob("*.json"))


def design(name: str) -> Design:
    return Design(AiIR.model_validate_json((FIXTURES / f"{name}.json").read_text("utf-8")), CATALOG)


@pytest.mark.parametrize("name", DESIGNS)
@pytest.mark.parametrize("lens", LENSES)
def test_the_blueprint_has_ten_sections_and_a_valid_diagram(name: str, lens: Lens) -> None:
    files = blueprint.generate(design(name), load_lens(CATALOG, lens))
    text = files["blueprint/README.md"]
    titles = [line[3:] for line in text.splitlines() if line.startswith("## ")]
    assert [t.split(".")[0] for t in titles] == [str(i) for i in range(1, 11)]
    assert "7. Eval plan" in titles and "9. Safety model" in titles
    assert files["blueprint/blueprint.pdf"].startswith("%PDF")
    assert "<h2>8. Context and latency budgets</h2>" in files["blueprint/index.html"]
    diagram = json.loads(files["blueprint/diagrams/architecture.json"])
    assert not errors("architecture", diagram)


def test_the_blueprint_credits_its_sources_and_predicts_no_quality() -> None:
    text = blueprint.generate(design("rag_chatbot"), load_lens(CATALOG, "aws"))[
        "blueprint/README.md"
    ]
    assert "https://github.com/rohitg00/ai-engineering-from-scratch" in text
    assert "https://github.com/openbot-hub/openbot" in text
    assert "Quality is measured, never predicted" in text
    assert "not a quote" in text


def test_the_blueprint_is_deterministic() -> None:
    lens = load_lens(CATALOG, "direct")
    assert blueprint.generate(design("tool_assistant"), lens) == blueprint.generate(
        design("tool_assistant"), lens
    )
