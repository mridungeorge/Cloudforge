"""HTTP API. Phase 0: IR shape, graph validation and catalog reads. Nothing is stored yet."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI
from pydantic import BaseModel

from cloudforge.catalog.loader import Catalog, load_catalog
from cloudforge.catalog.models import KindEntry, Region
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.schema import ir_json_schema
from cloudforge.ir.validate import Issue, validate_graph

app = FastAPI(title="CloudForge API", version="0.1.0")


@lru_cache
def get_catalog() -> Catalog:
    default = Path(__file__).resolve().parents[3] / "packages" / "catalog"
    return load_catalog(Path(os.environ.get("CLOUDFORGE_CATALOG_DIR", default)))


CatalogDep = Annotated[Catalog, Depends(get_catalog)]


class ValidationResult(BaseModel):
    valid: bool
    issues: list[Issue]


class CatalogResponse(BaseModel):
    version: str
    kinds: list[KindEntry]
    regions: dict[str, Region]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/ir/schema")
def ir_schema() -> dict[str, Any]:
    return ir_json_schema()


@app.post("/v1/ir/normalize")
def normalize(ir: ArchitectureIR) -> ArchitectureIR:
    """Parse and return the IR in canonical form."""
    return ir


@app.post("/v1/ir/validate")
def validate(ir: ArchitectureIR, catalog: CatalogDep) -> ValidationResult:
    issues = validate_graph(ir, catalog)
    return ValidationResult(valid=not issues, issues=issues)


@app.get("/v1/catalog")
def catalog_index(catalog: CatalogDep) -> CatalogResponse:
    return CatalogResponse(
        version=catalog.version,
        kinds=list(catalog.kinds.values()),
        regions=dict(catalog.regions),
    )
