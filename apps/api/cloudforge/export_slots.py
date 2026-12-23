"""Sandbox slots shared by cloud and AI exports (NFR-05).

Each export runs one sandbox container with up to 4 GB of memory. Cloud and AI exports used to
count their running jobs separately, so together they could start more sandboxes than the
machine has memory for. Both job tables register here and one limit covers them, plus one
running export per person, so a single account cannot hold every slot.
"""

import os
from collections.abc import Iterable, MutableMapping
from typing import Any

from fastapi import HTTPException

_tables: list[MutableMapping[str, Any]] = []


def register(table: MutableMapping[str, Any]) -> None:
    if not any(t is table for t in _tables):
        _tables.append(table)


def max_running() -> int:
    """Sandboxes at once on this machine. The Google Cloud VM (8 GB) sets 1."""
    return max(1, int(os.environ.get("CLOUDFORGE_MAX_SANDBOXES", "2")))


def _running() -> Iterable[Any]:
    for table in _tables:
        for job in list(table.values()):
            if job.status.status == "running":
                yield job


def claim(user_id: str) -> None:
    """Refuse a new export when the person already has one running or every slot is taken.
    Call with the job table's lock held, then add the job before releasing it."""
    running = list(_running())
    if user_id and any(getattr(job, "user_id", "") == user_id for job in running):
        raise HTTPException(429, "Your previous export is still being checked; wait for it.")
    if len(running) >= max_running():
        raise HTTPException(429, "Other exports are being checked; try again in a minute.")


def trim(table: MutableMapping[str, Any], kept: int) -> None:
    """Drop finished jobs, oldest first, until at most `kept` jobs remain. A project's newest
    finished job goes last, so another person's exports cannot push out a bundle that someone
    is about to download. Running jobs always stay."""
    finished = [key for key, job in table.items() if job.status.status != "running"]
    newest: dict[str, str] = {}
    for key in finished:
        newest[table[key].project_id] = key
    order = [k for k in finished if newest[table[k].project_id] != k]
    order += [k for k in finished if newest[table[k].project_id] == k]
    for key in order[: max(0, len(table) - kept)]:
        del table[key]
