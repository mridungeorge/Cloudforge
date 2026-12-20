"""JSON Schema export of the AI IR, consumed by the frontend."""

from collections.abc import Callable
from typing import Any

from cloudforge.ai.models import AiIR


def ai_ir_json_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        **AiIR.model_json_schema(by_alias=True),
    }


def ai_file_schemas() -> dict[str, tuple[str, Callable[[], dict[str, Any]]]]:
    """name -> (AI catalog files it covers, schema builder), as FILE_SCHEMAS for the cloud."""
    from cloudforge.ai.lenses import LensInfo, ModelTable, SlaTable
    from cloudforge.ai.library import AiLibraryFile
    from cloudforge.ai.patterns import AiPattern
    from cloudforge.ai.priorities import AiProfile
    from cloudforge.ai.review import AiRulesFile

    return {
        "lens": ("lenses/*.yaml", LensInfo.model_json_schema),
        "models": ("models/*.yaml", ModelTable.model_json_schema),
        "sla": ("sla/*.yaml", SlaTable.model_json_schema),
        "pattern": ("patterns/*.yaml", AiPattern.model_json_schema),
        "profile": ("profiles/*.yaml", AiProfile.model_json_schema),
        "rules": ("rules/*.yaml", AiRulesFile.model_json_schema),
        "library": ("library/*.yaml", AiLibraryFile.model_json_schema),
    }
