"""JSON Schema export of the IR, consumed by the frontend."""

from typing import Any

from cloudforge.ir.models import ArchitectureIR


def ir_json_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        **ArchitectureIR.model_json_schema(by_alias=True),
    }
