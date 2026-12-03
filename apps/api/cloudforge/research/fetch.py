"""Polite fetching with Scrapling's plain HTTP fetcher.

- Only hosts on the allowed list, before and after redirects.
- robots.txt is read once per host and obeyed. If it cannot be read, the host counts as blocked.
- At most one request per host per interval.
- No browser impersonation and no generated browser headers: the worker says who it is. The
  stealth and browser fetchers are never used; a page that blocks the worker is recorded as
  unreachable for a person to check by hand.
- The raw page is stored with its URL, time and content hash.
"""

import hashlib
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from protego import Protego

from cloudforge.research.sources import Settings, host_allowed

TIMEOUT_SECONDS = 30
MAX_BYTES = 5 * 1024 * 1024


@dataclass
class Page:
    url: str
    fetched_at: str
    status: int
    sha256: str
    body: bytes
    note: str = ""

    @property
    def ok(self) -> bool:
        return self.status == 200 and not self.note


class Fetcher:
    def __init__(
        self,
        settings: Settings,
        raw_dir: Path,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.raw_dir = raw_dir
        self.clock = clock
        self.sleep = sleep
        self._last: dict[str, float] = {}
        self._robots: dict[str, Protego | None] = {}
        self._session: Any = None

    def _get(self, url: str) -> Any:
        if self._session is None:
            from scrapling.fetchers import FetcherSession  # plain HTTP only

            proxy = os.environ.get("CLOUDFORGE_EGRESS_PROXY") or None
            self._session = FetcherSession(
                impersonate=None,
                stealthy_headers=False,
                headers={"User-Agent": self.settings.user_agent},
                timeout=TIMEOUT_SECONDS,
                retries=1,
                follow_redirects=True,
                max_redirects=5,
                proxy=proxy,
            ).__enter__()
        host = urlsplit(url).hostname or ""
        wait = (
            self._last.get(host, -1e9) + self.settings.min_seconds_between_requests - self.clock()
        )
        if wait > 0:
            self.sleep(wait)
        self._last[host] = self.clock()
        return self._session.get(url)

    def close(self) -> None:
        if self._session is not None:
            self._session.__exit__(None, None, None)
            self._session = None

    def _robots_for(self, url: str) -> Protego | None:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            try:
                response = self._get(origin + "/robots.txt")
                if response.status == 200:
                    self._robots[origin] = Protego.parse(response.body.decode("utf-8", "replace"))
                elif response.status in (404, 410):
                    self._robots[origin] = Protego.parse("")  # no rules: everything allowed
                else:
                    self._robots[origin] = None
            except Exception:
                self._robots[origin] = None
        return self._robots[origin]

    def fetch(self, url: str) -> Page:
        now = datetime.now(UTC).isoformat(timespec="seconds")
        if not host_allowed(url, self.settings.allowed_hosts):
            return Page(url, now, 0, "", b"", "host is not on the allowed list")
        robots = self._robots_for(url)
        if robots is None:
            return Page(url, now, 0, "", b"", "robots.txt could not be read; check by hand")
        if not robots.can_fetch(url, self.settings.user_agent):
            return Page(url, now, 0, "", b"", "robots.txt disallows this page; check by hand")
        try:
            response = self._get(url)
        except Exception as error:
            return Page(url, now, 0, "", b"", f"unreachable: {type(error).__name__}")
        final = str(getattr(response, "url", url) or url)
        if not host_allowed(final, self.settings.allowed_hosts):
            return Page(url, now, response.status, "", b"", f"redirected off the list to {final}")
        body: bytes = response.body or b""
        if len(body) > MAX_BYTES:
            return Page(url, now, response.status, "", b"", "page is larger than 5 MB")
        if response.status != 200:
            note = f"unreachable: HTTP {response.status}; check by hand"
            return Page(url, now, response.status, "", b"", note)
        digest = hashlib.sha256(body).hexdigest()
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        raw = self.raw_dir / f"{digest}.html"
        if not raw.exists():
            raw.write_bytes(body)
        return Page(url, now, 200, digest, body)
