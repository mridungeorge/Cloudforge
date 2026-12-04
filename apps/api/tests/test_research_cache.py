"""Research worker: the response cache with conditional GET, and adaptive selectors that keep
reading the same part of a page after a redesign (brief section 16). Covers FR-18."""

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from cloudforge.research.fetch import Fetcher
from cloudforge.research.sources import Settings
from cloudforge.research.text import candidate_elements

ETAG = '"v1"'


def settings() -> Settings:
    return Settings(frozenset({"127.0.0.1"}), 0.0, "CloudForge-research/test", ())


PAGE = b"<html><body><main><p>Uptime of at least 99.99% a month.</p></main></body></html>"


class Conditional:
    """A site that answers 304 when the client sends back the current ETag."""

    def __init__(self) -> None:
        self.etag = ETAG
        self.body = PAGE
        self.seen: list[str | None] = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/robots.txt":
                    status, body, headers = 200, b"User-agent: *\n", {}
                else:
                    site.seen.append(self.headers.get("If-None-Match"))
                    if self.headers.get("If-None-Match") == site.etag:
                        status, body, headers = 304, b"", {"ETag": site.etag}
                    else:
                        status, body = 200, site.body
                        headers = {
                            "ETag": site.etag,
                            "Last-Modified": "Tue, 01 Dec 2026 00:00:00 GMT",
                        }
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/sla/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def site() -> Iterator[Conditional]:
    s = Conditional()
    yield s
    s.server.shutdown()


def test_an_unchanged_page_is_not_downloaded_again(site: Conditional, tmp_path: Path) -> None:
    first = Fetcher(settings(), tmp_path).fetch(site.url)
    assert first.ok and first.body == PAGE
    second = Fetcher(settings(), tmp_path).fetch(site.url)
    assert site.seen == [None, ETAG]  # the second request was conditional
    assert second.ok and second.sha256 == first.sha256 and second.body == PAGE


def test_a_changed_page_is_downloaded_and_cached_again(site: Conditional, tmp_path: Path) -> None:
    first = Fetcher(settings(), tmp_path).fetch(site.url)
    site.etag, site.body = '"v2"', PAGE.replace(b"99.99", b"99.95")
    second = Fetcher(settings(), tmp_path).fetch(site.url)
    assert second.sha256 != first.sha256 and b"99.95" in second.body
    Fetcher(settings(), tmp_path).fetch(site.url)
    assert site.seen[-1] == '"v2"'


def test_a_lost_copy_means_a_plain_fetch(site: Conditional, tmp_path: Path) -> None:
    first = Fetcher(settings(), tmp_path).fetch(site.url)
    (tmp_path / f"{first.sha256}.html").unlink()
    again = Fetcher(settings(), tmp_path).fetch(site.url)
    assert site.seen[-1] is None and again.body == PAGE


BEFORE = (
    b"<html><body><nav><li>Pricing 50% off</li></nav><main class='doc'><h1>Compute SLA</h1>"
    b"<p>Monthly uptime of at least 99.99% for instances.</p></main>"
    b"<footer><p>Save 20% today</p></footer></body></html>"
)
AFTER = BEFORE.replace(b"<main class='doc'>", b"<div class='doc'>").replace(b"</main>", b"</div>")


def test_adaptive_selectors_follow_the_content_after_a_redesign(tmp_path: Path) -> None:
    store = tmp_path / "selectors.db"
    url = "https://docs.example.com/sla/"
    before = candidate_elements(BEFORE, url, store)
    assert set(before) == {"Compute SLA", "Monthly uptime of at least 99.99% for instances."}
    after = candidate_elements(AFTER, url, store)
    assert "Monthly uptime of at least 99.99% for instances." in after
    assert not any("50%" in line or "20%" in line for line in after)


def test_without_a_store_the_whole_page_is_read() -> None:
    lines = candidate_elements(AFTER, "https://docs.example.com/sla/")
    assert "Save 20% today" in lines
