"""Chat for AI projects: the same streamed, saved turn as cloud chat (AFR-03).

History is read from /v1/projects/{id}/chat, which does not depend on the design's domain.
"""

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from cloudforge import ratelimit
from cloudforge.agent.api import _MOVED, Domain, LLMDep, NewMessage, begin
from cloudforge.ai.agent import TASK, AiTurnResult, run_ai_turn
from cloudforge.ai.catalog import AiCatalog
from cloudforge.ai.deps import AiCatalogDep
from cloudforge.ai.ops import apply_ai_ops
from cloudforge.auth import EDITOR, CurrentUser
from cloudforge.ir.ops import OpError
from cloudforge.projects_store import StoreDep
from cloudforge.store import AiProjectState, Conflict, NotFound

router = APIRouter(prefix="/v1/ai", tags=["ai"])


def _save(
    store: Any, catalog: AiCatalog, start: AiProjectState, result: AiTurnResult
) -> tuple[int, str | None]:
    """Append the turn as one version, replaying it if the canvas moved on meanwhile."""
    if not result.ops:
        return start.version, None
    try:
        saved: int = store.ai_append(start.id, start.version, result.ir).version
        return saved, None
    except Conflict:
        head = store.ai_get(start.id)
        try:
            ir = apply_ai_ops(head.ir, result.ops, catalog)
            saved = store.ai_append(start.id, head.version, ir).version
            return saved, None
        except (OpError, Conflict) as error:
            return head.version, f"{_MOVED}: {error}"


AI = Domain(TASK, run_ai_turn, _save)


@router.post("/projects/{project_id}/chat", dependencies=EDITOR)
def chat(
    project_id: str,
    body: NewMessage,
    user: CurrentUser,
    store: StoreDep,
    catalog: AiCatalogDep,
    llm: LLMDep,
) -> StreamingResponse:
    ratelimit.check("chat", user.id)
    try:
        start = store.ai_get(project_id)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    return begin(start, body, store, catalog, llm, AI)
