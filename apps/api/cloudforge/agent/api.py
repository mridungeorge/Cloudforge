"""Chat routes: one streamed turn at a time per project, saved as one version."""

import json
import logging
import queue
import threading
import uuid
from collections.abc import Callable, Iterator
from contextvars import copy_context
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from cloudforge import ratelimit
from cloudforge.agent.context import load_prompt
from cloudforge.agent.graph import TASK, TurnResult, run_turn, user_text
from cloudforge.assist import call_row
from cloudforge.assist import router as intent
from cloudforge.auth import EDITOR, VIEWER, CurrentUser
from cloudforge.catalog.loader import Catalog
from cloudforge.deps import CatalogDep
from cloudforge.ir.ops import OpError, apply_ops
from cloudforge.llm.client import LLMClient, credentials_available, data_notice
from cloudforge.llm.config import TaskName, load_config
from cloudforge.projects import StoreDep
from cloudforge.store import Conflict, NotFound, ProjectState, Store

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1")
NO_CREDENTIALS = (
    "Chat is unavailable: set ANTHROPIC_API_KEY or NVIDIA_API_KEY for the API process. "
    "The canvas and the engines work without it."
)
_busy: set[str] = set()
_lock = threading.Lock()
_MOVED = "The design changed during this turn, so nothing was saved"


@lru_cache
def _client() -> LLMClient:
    return LLMClient(load_config())


def get_llm() -> LLMClient | None:
    return _client() if credentials_available() else None


LLMDep = Annotated[LLMClient | None, Depends(get_llm)]


class ChatStatus(BaseModel):
    available: bool
    reason: str | None = None
    notice: str | None = None  # who receives the text; shown beside every box that sends it


class ChatMessage(BaseModel):
    author: str
    text: str
    version_before: int | None
    version_after: int | None
    created_at: str


class NewMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=40_000)


@router.get("/chat/status")
def chat_status(llm: LLMDep) -> ChatStatus:
    if llm is None:
        return ChatStatus(available=False, reason=NO_CREDENTIALS)
    return ChatStatus(available=True, notice=data_notice())


@router.get("/projects/{project_id}/chat", dependencies=VIEWER)
def chat_history(project_id: str, store: StoreDep) -> list[ChatMessage]:
    try:
        return [ChatMessage(**row) for row in store.messages(project_id)]
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error


def _save(
    store: Store, catalog: Catalog, start: ProjectState, result: TurnResult
) -> tuple[int, str | None]:
    """Append the turn as one version, replaying it if the canvas moved on meanwhile."""
    if not result.ops:
        return start.version, None
    try:
        return store.append(start.id, start.version, result.ir).version, None
    except Conflict:
        head = store.get(start.id)
        try:
            ir = apply_ops(head.ir, result.ops, catalog)
            return store.append(start.id, head.version, ir).version, None
        except (OpError, Conflict) as error:
            return (
                head.version,
                f"{_MOVED}: {error}",
            )


@dataclass(frozen=True)
class Domain:
    """What differs between a cloud turn and an AI turn: the task, the turn and the save."""

    task: TaskName
    run: Callable[..., Any]
    save: Callable[[Store, Any, Any, Any], tuple[int, str | None]]


CLOUD = Domain(TASK, run_turn, _save)


def replayed(messages: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """Earlier messages for the model. A pasted document stays wrapped as data in later turns too,
    not only in the turn it was pasted."""
    return [
        (m["author"], user_text(m["text"]) if m["author"] == "user" else m["text"])
        for m in messages
    ]


def _work(
    llm: LLMClient,
    store: Store,
    catalog: Any,
    start: Any,
    message: str,
    events: "queue.Queue[dict[str, Any] | None]",
    remaining: Any,
    domain: Domain = CLOUD,
) -> None:
    trace = uuid.uuid4().hex
    try:
        history = replayed(store.messages(start.id))
        store.add_message(start.id, "user", message, trace, start.version, start.version)
        # Guardrail 1: off-topic and policy requests never reach the architect.
        routed = intent.route(llm, message)
        if routed.turn is not None:
            remaining -= routed.turn.cost_usd
            store.add_llm_call(
                start.id,
                call_row(intent.TASK, routed.turn, routed.prompt_version, trace)
                | {"ir_version_before": start.version, "ir_version_after": start.version},
            )
        elif routed.error is not None and routed.error.cost_usd > 0:
            # A router call that failed after the model answered (a refusal, a cut-off or bad
            # JSON) was still billed, so it counts against the monthly budget too.
            remaining -= routed.error.cost_usd
            store.add_llm_call(
                start.id,
                {
                    "model": llm.config.tasks[intent.TASK].model,
                    "cost_usd": str(routed.error.cost_usd),
                    "stop_reason": routed.error.code,
                    "trace_id": trace,
                    "task": intent.TASK,
                    "prompt_version": routed.prompt_version,
                    "ir_version_before": start.version,
                    "ir_version_after": start.version,
                },
            )
        if routed.refusal:
            store.add_message(
                start.id, "assistant", routed.refusal, trace, start.version, start.version
            )
            events.put({"type": "text", "delta": routed.refusal})
            events.put(
                {
                    "type": "done",
                    "version_before": start.version,
                    "version_after": start.version,
                    "changes": [],
                    "cost_usd": str(routed.turn.cost_usd if routed.turn else 0),
                    "stopped": None,
                    "fallback": False,
                    "model": routed.turn.model if routed.turn else None,
                    "intent": routed.intent,
                }
            )
            return
        result = domain.run(
            llm, catalog, start.ir, history, message, emit=events.put, spend_limit=remaining
        )
        version, problem = domain.save(store, catalog, start, result)
        text = result.text + (f"\n\n{problem}" if problem else "")
        store.add_message(start.id, "assistant", text, trace, start.version, version)
        _, prompt_version = load_prompt(domain.task)
        tool_calls = [
            {"name": n, "valid": v}
            for n, v in zip(result.tool_calls, result.tool_calls_valid, strict=True)
        ]
        failed_cost = result.cost_usd - sum(c.cost_usd for c in result.calls)
        rows: list[dict[str, Any]] = [
            {
                "model": c.model,
                "input_tokens": c.input_tokens,
                "output_tokens": c.output_tokens,
                "cache_read_tokens": c.cache_read_tokens,
                "cache_write_tokens": c.cache_write_tokens,
                "cost_usd": str(c.cost_usd),
                "first_token_ms": c.first_token_ms,
                "total_ms": c.total_ms,
                "stop_reason": c.stop_reason,
                "used_fallback": c.used_fallback,
                "retry_count": c.retries,
            }
            for c in result.calls
        ]
        if result.stopped in ("refusal", "max_tokens", "unavailable", "auth", "error"):
            rows.append(
                {
                    "model": llm.config.tasks[domain.task].model,
                    "cost_usd": str(failed_cost),
                    "stop_reason": result.stopped,
                }
            )
        for index, row in enumerate(rows):
            store.add_llm_call(
                start.id,
                row
                | {
                    "trace_id": trace,
                    "task": domain.task,
                    "prompt_version": prompt_version,
                    "ir_version_before": start.version,
                    "ir_version_after": version,
                    "tool_calls": tool_calls if index == 0 else [],
                },
            )
        if problem:
            events.put({"type": "text", "delta": f"\n\n{problem}"})
        events.put(
            {
                "type": "done",
                "version_before": start.version,
                "version_after": version,
                "changes": result.changes if not problem else [],
                "cost_usd": str(result.cost_usd),
                "stopped": result.stopped,
                "fallback": any(c.used_fallback for c in result.calls),
                "model": result.calls[-1].model if result.calls else None,
            }
        )
    except Exception:
        log.exception("chat turn %s failed", trace)
        events.put({"type": "error", "message": "The turn failed. The design is unchanged."})
    finally:
        with _lock:
            _busy.discard(start.id)
        events.put(None)


def _stream(events: "queue.Queue[dict[str, Any] | None]") -> Iterator[str]:
    while (event := events.get()) is not None:
        yield f"data: {json.dumps(event)}\n\n"


@router.post("/projects/{project_id}/chat", dependencies=EDITOR)
def chat(
    project_id: str,
    body: NewMessage,
    user: CurrentUser,
    store: StoreDep,
    catalog: CatalogDep,
    llm: LLMDep,
) -> StreamingResponse:
    ratelimit.check("chat", user.id)
    try:
        start = store.get(project_id)
    except NotFound as error:
        raise HTTPException(404, f"not found: {error}") from error
    return begin(start, body, store, catalog, llm, CLOUD)


def begin(
    start: Any,
    body: NewMessage,
    store: Any,
    catalog: Any,
    llm: LLMClient | None,
    domain: Domain,
) -> StreamingResponse:
    """Start one streamed turn on a project of either domain."""
    project_id: str = start.id
    if llm is None:
        raise HTTPException(503, NO_CREDENTIALS)
    budget = llm.config.budgets.per_project_month_usd
    remaining = budget - store.month_spend(project_id)
    if remaining <= 0:
        raise HTTPException(
            429, f"Chat is paused: this project used its USD {budget} model budget this month."
        )
    with _lock:
        if project_id in _busy:
            raise HTTPException(409, "a reply is still being written for this project")
        _busy.add(project_id)
    events: queue.Queue[dict[str, Any] | None] = queue.Queue()
    # The turn finishes and is saved even if the browser goes away.
    threading.Thread(
        target=copy_context().run,
        args=(_work, llm, store, catalog, start, body.message, events, remaining, domain),
        daemon=True,
    ).start()
    return StreamingResponse(
        _stream(events),
        media_type="text/event-stream",
        headers={"cache-control": "no-cache, no-transform"},
    )
