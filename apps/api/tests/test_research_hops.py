"""The research fetcher checks the allowed list on every redirect hop and caps what it reads."""

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from cloudforge.research import fetch
from cloudforge.research.fetch import Fetcher
from cloudforge.research.sources import Settings

ROBOTS = b"User-agent: *\nAllow: /\n"


class Server:
    """A local site on one loopback address; routes map a path to (status, body, headers)."""

    def __init__(self, host: str) -> None:
        self.routes: dict[str, tuple[int, bytes, dict[str, str]]] = {
            "/robots.txt": (200, ROBOTS, {})
        }
        self.hits: list[str] = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                server.hits.append(self.path)
                status, body, headers = server.routes.get(self.path, (404, b"", {}))
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                pass

        self.http = ThreadingHTTPServer((host, 0), Handler)
        self.base = f"http://{host}:{self.http.server_address[1]}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


@pytest.fixture
def sites() -> Iterator[tuple[Server, Server]]:
    allowed, other = Server("127.0.0.1"), Server("127.0.0.2")
    yield allowed, other
    allowed.http.shutdown()
    other.http.shutdown()


def settings() -> Settings:
    return Settings(frozenset({"127.0.0.1"}), 0.0, "CloudForge-research/test", ())


def test_a_redirect_off_the_list_is_never_requested(
    sites: tuple[Server, Server], tmp_path: Path
) -> None:
    allowed, other = sites
    other.routes["/sla/"] = (200, b"<p>elsewhere</p>", {})
    allowed.routes["/moved/"] = (302, b"", {"Location": other.base + "/sla/"})
    page = Fetcher(settings(), tmp_path).fetch(allowed.base + "/moved/")
    assert not page.ok and "off the list" in page.note
    assert other.hits == []  # not even requested


def test_a_redirect_within_the_list_is_followed(
    sites: tuple[Server, Server], tmp_path: Path
) -> None:
    allowed, _ = sites
    allowed.routes["/moved/"] = (301, b"", {"Location": "/sla/"})
    allowed.routes["/sla/"] = (200, b"<p>here</p>", {})
    page = Fetcher(settings(), tmp_path).fetch(allowed.base + "/moved/")
    assert page.ok and page.body == b"<p>here</p>"


def test_too_many_redirects_are_refused(sites: tuple[Server, Server], tmp_path: Path) -> None:
    allowed, _ = sites
    allowed.routes["/loop/"] = (302, b"", {"Location": "/loop/"})
    page = Fetcher(settings(), tmp_path).fetch(allowed.base + "/loop/")
    assert not page.ok
    assert allowed.hits.count("/loop/") <= fetch.MAX_REDIRECTS + 1


def test_a_page_over_the_size_limit_is_not_read(
    sites: tuple[Server, Server], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    allowed, _ = sites
    monkeypatch.setattr(fetch, "MAX_BYTES", 1000)
    allowed.routes["/big/"] = (200, b"x" * 5000, {})
    page = Fetcher(settings(), tmp_path).fetch(allowed.base + "/big/")
    assert not page.ok and "larger than" in page.note
