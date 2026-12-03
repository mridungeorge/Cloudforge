"""HTTP API."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI
from pydantic import BaseModel

from cloudforge import auth, engines_api, export_api, priorities_api
from cloudforge.agent import api as chat_api
from cloudforge.catalog.models import KindEntry, Region
from cloudforge.deps import CatalogDep
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.schema import ir_json_schema
from cloudforge.ir.validate import Issue, validate_graph
from cloudforge.llm.client import LLMClient, credentials_available
from cloudforge.llm.config import load_config
from cloudforge.projects import get_store, router

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Report a model id in config/llm.yaml that does not exist before a user meets it."""
    if credentials_available():
        try:
            LLMClient(load_config()).verify_models()
        except Exception:  # chat will report its own errors; the rest of the app still works
            log.exception("could not confirm the configured models")
    yield


app = FastAPI(title="CloudForge API", version="0.1.0", lifespan=lifespan)

app.include_router(auth.router)
app.include_router(router)
app.include_router(priorities_api.router)
app.include_router(engines_api.router, dependencies=[Depends(auth.current_user)])
app.include_router(chat_api.router)
app.include_router(export_api.router)
__all__ = ["app", "get_store"]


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
