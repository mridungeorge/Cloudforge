"""Sliding-window rate limits for model and generation endpoints (brief section 12).

Kept in memory and keyed by user (by address and email for sign-in), so a restart or a second
API process starts counting again.
"""

import math
import os
import threading
import time
from collections import deque

from fastapi import HTTPException, Request

HOUR = 3600
# Route group: (environment variable, requests allowed in an hour).
LIMITS = {
    "export": ("CLOUDFORGE_EXPORTS_PER_HOUR", 20),
    "chat": ("CLOUDFORGE_CHAT_PER_HOUR", 120),
    "auth": ("CLOUDFORGE_LOGINS_PER_HOUR", 30),
    "assist": ("CLOUDFORGE_ASSIST_PER_HOUR", 30),
    "lab": ("CLOUDFORGE_LAB_PASTES_PER_HOUR", 30),
    # Cost, availability and review runs: each can take seconds of CPU on a large design.
    "comments": ("CLOUDFORGE_COMMENTS_PER_HOUR", 120),
    "engines": ("CLOUDFORGE_ENGINE_RUNS_PER_HOUR", 1200),
    # Every edit stores a whole copy of the design, so edits and new designs are counted too.
    "edits": ("CLOUDFORGE_EDITS_PER_HOUR", 1200),
    "projects": ("CLOUDFORGE_NEW_DESIGNS_PER_HOUR", 60),
}
HEAVY = 10
"""What one call that measures many copies of a design, or generates every file, is charged in
engine runs: suggestions and options price and review up to 12 copies, and the code preview
runs the generators."""
MAX_KEYS = 50_000
"""Keys held at once. Sign-in keys include the email sent, so callers can invent new ones."""


class Limiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def wait(self, key: str, limit: int, window: float, now: float, cost: int = 1) -> int:
        """Record a request that counts `cost` times and return 0, or return the seconds to wait
        without recording it."""
        with self._lock:
            # Re-inserted on each use, so the dict runs from least to most recently used.
            hits = self._hits.pop(key, None)
            hits = deque() if hits is None else hits
            self._hits[key] = hits
            if len(self._hits) > MAX_KEYS:
                self._trim(now - window, key)
            while hits and hits[0] <= now - window:
                hits.popleft()
            if cost > limit:
                return int(window)
            if len(hits) + cost > limit:
                # Wait until enough of the oldest hits leave the window to make room.
                oldest = hits[len(hits) + cost - limit - 1]
                return max(1, math.ceil(oldest + window - now))
            hits.extend([now] * cost)
            return 0

    def _trim(self, expired: float, current: str) -> None:
        """Drop keys with no hit inside the window; if that is not enough, the least recent."""
        stale = [k for k, h in self._hits.items() if k != current and (not h or h[-1] <= expired)]
        for key in stale:
            del self._hits[key]
        # Trim well below the cap so this full pass runs at most once per tenth of MAX_KEYS.
        while len(self._hits) > MAX_KEYS * 9 // 10:
            del self._hits[next(iter(self._hits))]

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = Limiter()


def address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def check(group: str, key: str, cost: int = 1) -> None:
    variable, default = LIMITS[group]
    limit = int(os.environ.get(variable, default))
    if seconds := limiter.wait(f"{group}:{key}", limit, HOUR, time.monotonic(), cost):
        raise HTTPException(
            429,
            f"Too many requests. Try again in {seconds} seconds.",
            headers={"retry-after": str(seconds)},
        )
