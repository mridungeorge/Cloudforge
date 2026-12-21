"""Polite fetching with Scrapling's plain HTTP fetcher.

- Only hosts on the allowed list, before and after redirects.
- robots.txt is read once per host and obeyed. If it cannot be read, the host counts as blocked.
- At most one request per host per interval.
- No browser impersonation and no generated browser headers: the worker says who it is. The
  stealth and browser fetchers are never used; a page that blocks the worker is recorded as
  unreachable for a person to check by hand.
- The raw page is stored with its URL, time and content hash.
- Responses are cached: the next fetch of a page sends its ETag and Last-Modified back, and a
  304 answer reuses the stored copy, so an unchanged page is not downloaded again.
"""

import hashlib
import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from protego import Protego

from cloudforge.research.sources import Settings, host_allowed

TIMEOUT_SECONDS = 30
MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 5
_REDIRECTS = {301, 302, 303, 307, 308}


class OffList(Exception):
    """A redirect pointed at a host that is not on the allowed list."""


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
        self.cache_file = raw_dir / "cache.json"
        # Scrapling's adaptive selector store (research/text.py).
        self.selectors: Path | None = raw_dir / "selectors.db"

    def _cache(self) -> dict[str, dict[str, str]]:
        try:
            found: dict[str, dict[str, str]] = json.loads(self.cache_file.read_text("utf-8"))
            return found
        except (OSError, ValueError):
            return {}

    def _remember(self, url: str, entry: dict[str, str]) -> None:
        cache = self._cache()
        cache[url] = entry
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.cache_file.write_text(json.dumps(cache, indent=1, sort_keys=True), "utf-8")

    def _get(self, url: str, extra: dict[str, str] | None = None) -> Any:
        if self._session is None:
            from scrapling.fetchers import FetcherSession  # plain HTTP only

            proxy = os.environ.get("CLOUDFORGE_EGRESS_PROXY") or None
            self._session = FetcherSession(
                impersonate=None,
                stealthy_headers=False,
                headers={"User-Agent": self.settings.user_agent},
                timeout=TIMEOUT_SECONDS,
                retries=1,
                follow_redirects=False,  # followed one hop at a time in _get, each one checked
                proxy=proxy,
            ).__enter__()
            # curl stops reading past the limit, so a large page is never held in memory whole.
            # Scrapling has no option for it; without this, fetch() still checks the size after.
            from curl_cffi import CurlOpt

            curl = getattr(self._session, "_curl_session", None)
            if curl is not None:
                curl.curl_options[CurlOpt.MAXFILESIZE_LARGE] = MAX_BYTES
        for _ in range(MAX_REDIRECTS + 1):
            if not host_allowed(url, self.settings.allowed_hosts):
                raise OffList(url)
            response = self._hop(url, extra)
            headers = {k.lower(): str(v) for k, v in dict(response.headers or {}).items()}
            if response.status not in _REDIRECTS or not headers.get("location"):
                return response
            url = urljoin(url, headers["location"])
        raise OffList(f"more than {MAX_REDIRECTS} redirects")

    def _hop(self, url: str, extra: dict[str, str] | None) -> Any:
        host = urlsplit(url).hostname or ""
        wait = (
            self._last.get(host, -1e9) + self.settings.min_seconds_between_requests - self.clock()
        )
        if wait > 0:
            self.sleep(wait)
        self._last[host] = self.clock()
        if extra:
            return self._session.get(url, headers={"User-Agent": self.settings.user_agent} | extra)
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
        cached = self._cache().get(url, {})
        stored = self.raw_dir / f"{cached.get('sha256', '')}.html"
        conditional = {}
        if cached.get("sha256") and stored.is_file():
            if cached.get("etag"):
                conditional["If-None-Match"] = cached["etag"]
            if cached.get("last_modified"):
                conditional["If-Modified-Since"] = cached["last_modified"]
        try:
            response = self._get(url, conditional)
        except OffList as error:
            return Page(url, now, 0, "", b"", f"redirected off the list to {error}")
        except Exception as error:
            if "maximum file size" in str(error).lower():
                return Page(url, now, 0, "", b"", "page is larger than 5 MB")
            return Page(url, now, 0, "", b"", f"unreachable: {type(error).__name__}")
        final = str(getattr(response, "url", url) or url)
        if not host_allowed(final, self.settings.allowed_hosts):
            return Page(url, now, response.status, "", b"", f"redirected off the list to {final}")
        if response.status == 304 and conditional:  # unchanged since the stored copy
            return Page(url, now, 200, cached["sha256"], stored.read_bytes())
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
        headers = {
            k.lower(): str(v) for k, v in dict(getattr(response, "headers", {}) or {}).items()
        }
        entry = {"sha256": digest, "fetched_at": now}
        if headers.get("etag"):
            entry["etag"] = headers["etag"]
        if headers.get("last-modified"):
            entry["last_modified"] = headers["last-modified"]
        self._remember(url, entry)
        return Page(url, now, 200, digest, body)
