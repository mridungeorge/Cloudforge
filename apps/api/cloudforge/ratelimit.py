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
}


class Limiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def wait(self, key: str, limit: int, window: float, now: float) -> int:
        """Record a request and return 0, or return the seconds to wait without recording it."""
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= limit:
                return max(1, math.ceil(hits[0] + window - now)) if hits else int(window)
            hits.append(now)
            return 0

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = Limiter()


def address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def check(group: str, key: str) -> None:
    variable, default = LIMITS[group]
    limit = int(os.environ.get(variable, default))
    if seconds := limiter.wait(f"{group}:{key}", limit, HOUR, time.monotonic()):
        raise HTTPException(
            429,
            f"Too many requests. Try again in {seconds} seconds.",
            headers={"retry-after": str(seconds)},
        )
