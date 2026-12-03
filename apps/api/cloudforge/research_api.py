"""The research review queue (brief section 16): list proposed changes, approve or reject them.

Only reviewers named in CLOUDFORGE_REVIEWERS (comma-separated emails) can see or decide items;
for everyone else the routes do not exist. Approving records the decision only: the catalog
changes when someone runs ``research_worker.py apply``, bumps the catalog version and runs the
golden tests.
"""

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from cloudforge.auth import User, current_user
from cloudforge.deps import ROOT
from cloudforge.research.queue import Conflict, NotFound, Queue, Review

router = APIRouter(prefix="/v1/research", tags=["research"])


def queue_path() -> Path:
    return Path(os.environ.get("CLOUDFORGE_RESEARCH_DB", ROOT / ".data" / "research.db"))


@lru_cache
def _queue(path: Path) -> Queue:
    return Queue(path)


def get_queue() -> Queue:
    return _queue(queue_path())


def reviewer(user: Annotated[User, Depends(current_user)]) -> User:
    allowed = {
        e.strip().lower() for e in os.environ.get("CLOUDFORGE_REVIEWERS", "").split(",") if e
    }
    if user.email.lower() not in allowed:
        raise HTTPException(404, "not found")
    return user


ReviewerDep = Annotated[User, Depends(reviewer)]
QueueDep = Annotated[Queue, Depends(get_queue)]


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]


@router.get("/reviews")
def list_reviews(
    user: ReviewerDep,
    queue: QueueDep,
    status: Literal["pending", "approved", "rejected", "applied"] | None = "pending",
) -> list[Review]:
    return queue.list(status)


@router.post("/reviews/{review_id}")
def decide(review_id: str, body: Decision, user: ReviewerDep, queue: QueueDep) -> Review:
    try:
        return queue.decide(review_id, body.decision == "approve", user.id)
    except NotFound:
        raise HTTPException(404, "not found") from None
    except Conflict as error:
        raise HTTPException(409, str(error)) from None
