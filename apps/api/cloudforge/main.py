"""HTTP API."""

import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from cloudforge import (
    account_api,
    assist_api,
    auth,
    engines_api,
    export_api,
    github_api,
    lab_api,
    library_api,
    preview_api,
    priorities_api,
    privacy_api,
    project_data_api,
    research_api,
    simulate_api,
    team_api,
)
from cloudforge.agent import api as chat_api
from cloudforge.agent.patterns import load_patterns
from cloudforge.ai import api as ai_api
from cloudforge.catalog.models import KindEntry, Region
from cloudforge.catalog.services import Need, load_needs, load_supported
from cloudforge.deps import CatalogDep
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.schema import ir_json_schema
from cloudforge.ir.validate import Issue, validate_graph
from cloudforge.llm.client import LLMClient, credentials_available
from cloudforge.llm.config import load_config
from cloudforge.projects import get_store, router
from cloudforge.supabase import Forbidden, SupabaseError

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Report a model id in config/llm.yaml that does not exist before a user meets it."""
    if credentials_available():
        try:
            for warning in LLMClient(load_config()).verify_models():
                log.warning(warning)
        except Exception:  # chat will report its own errors; the rest of the app still works
            log.exception("could not confirm the configured models")
    yield


# The interactive docs and the full route list are for development. A public deployment sets
# CLOUDFORGE_API_DOCS=0, so strangers do not get a map of every route.
_docs = os.environ.get("CLOUDFORGE_API_DOCS", "1") != "0"
app = FastAPI(
    title="CloudForge API",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if _docs else None,
    redoc_url="/redoc" if _docs else None,
    openapi_url="/openapi.json" if _docs else None,
)


@app.middleware("http")
async def renewed_session(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Send the new tokens when sign-in renewed them during this request."""
    response = await call_next(request)
    session = getattr(request.state, "renewed", None)
    if session is not None and request.url.path != "/v1/auth/logout":
        auth.set_session_cookies(response, request, session)
    return response


@app.exception_handler(SupabaseError)
async def supabase_down(_: Request, error: SupabaseError) -> JSONResponse:
    log.error("supabase: %s", error)
    return JSONResponse({"detail": "the database or sign-in service is unavailable"}, 503)


@app.exception_handler(Forbidden)
async def not_allowed(_: Request, error: Forbidden) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 403)


app.include_router(auth.router)
app.include_router(router)
app.include_router(priorities_api.router)
app.include_router(engines_api.router, dependencies=[Depends(auth.current_user)])
app.include_router(simulate_api.router, dependencies=[Depends(auth.current_user)])
app.include_router(chat_api.router)
app.include_router(export_api.router)
app.include_router(research_api.router)
app.include_router(library_api.router)
app.include_router(assist_api.router)
app.include_router(privacy_api.router)
app.include_router(project_data_api.router)
app.include_router(account_api.router)
app.include_router(github_api.router)
app.include_router(lab_api.router)
app.include_router(team_api.router)
app.include_router(preview_api.router, dependencies=[Depends(auth.current_user)])
app.include_router(ai_api.router)
__all__ = ["app", "get_store"]


class ValidationResult(BaseModel):
    valid: bool
    issues: list[Issue]


class CatalogResponse(BaseModel):
    version: str
    kinds: list[KindEntry]
    regions: dict[str, Region]


class ListedService(BaseModel):
    id: str
    name: str
    category: str
    url: str
    summary: str
    aliases: list[str]
    kind: str | None
    """The neutral kind that already deploys this service with prices and Terraform, if any."""


@app.get("/health")
def health(store: Annotated[Any, Depends(get_store)]) -> Response:
    """Answers only when the database does too, so the release gate and the uptime check see a
    release that cannot reach Cloud SQL as down."""
    ping = getattr(store, "ping", None)
    try:
        if ping is not None:
            ping()
    except Exception:
        log.exception("health check: the database did not answer")
        return JSONResponse({"status": "database unavailable"}, status_code=503)
    return JSONResponse({"status": "ok"})


@app.get("/v1/ir/schema")
def ir_schema() -> dict[str, Any]:
    return ir_json_schema()


@app.post("/v1/ir/normalize", dependencies=[Depends(auth.current_user)])
def normalize(ir: ArchitectureIR) -> ArchitectureIR:
    """Parse and return the IR in canonical form."""
    return ir


@app.post("/v1/ir/validate", dependencies=[Depends(auth.current_user)])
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


class Template(BaseModel):
    """A reference pattern a new design can start from."""

    id: str
    title: str
    summary: str
    use_when: str
    avoid_when: str
    parts: list[str]


@app.get("/v1/catalog/templates", dependencies=[Depends(auth.current_user)])
def catalog_templates(catalog: CatalogDep) -> list[Template]:
    return [
        Template(
            **p.model_dump(include={"id", "title", "summary", "use_when", "avoid_when"}),
            parts=list(dict.fromkeys(catalog.kinds[n.kind].title for n in p.nodes)),
        )
        for p in load_patterns(catalog.root).values()
    ]


@app.get("/v1/catalog/needs", dependencies=[Depends(auth.current_user)])
def catalog_needs(catalog: CatalogDep) -> list[Need]:
    """Everyday needs and the services that meet them, for finding one without its name."""
    return load_needs(catalog.root)


@app.get("/v1/catalog/services", dependencies=[Depends(auth.current_user)])
def catalog_services(catalog: CatalogDep) -> dict[str, list[ListedService]]:
    """Every service each cloud offers, from the provider's own list."""
    supported = load_supported(catalog.root)
    return {
        cloud: [
            ListedService(**s.model_dump(exclude={"hidden"}), kind=supported[cloud].get(s.id))
            for s in listed.services
            if not s.hidden
        ]
        for cloud, listed in catalog.services.items()
    }
