"""A forward proxy that only opens HTTPS tunnels to allowed hosts (brief section 16).

The research worker's container has no route out except through this proxy, so it can reach the
provider documentation hosts in packages/catalog/research/sources.yaml and nothing else. Only
CONNECT to port 443 is accepted; plain HTTP and every other host get 403.

    python apps/workers/egress_proxy.py [--port 3128] [--sources path/to/sources.yaml]
"""

import argparse
import asyncio
import logging
from pathlib import Path

import yaml

log = logging.getLogger("egress")
DEFAULT_SOURCES = Path(__file__).resolve().parents[2] / "packages/catalog/research/sources.yaml"


def load_allowed(path: Path) -> frozenset[str]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return frozenset(h.lower() for h in data["allowed_hosts"])


def permitted(request_line: str, allowed: frozenset[str]) -> tuple[str, int] | None:
    """The host and port to open for a request line, or None when it is refused."""
    parts = request_line.split()
    if len(parts) != 3 or parts[0].upper() != "CONNECT":
        return None
    host, _, port = parts[1].rpartition(":")
    host = host.strip("[]").lower()
    if port != "443" or host not in allowed:
        return None
    return host, 443


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        writer.close()


def handler(allowed: frozenset[str]):  # type: ignore[no-untyped-def]
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=10)
        except (TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            writer.close()
            return
        line = head.split(b"\r\n", 1)[0].decode("latin-1")
        target = permitted(line, allowed)
        if target is None:
            log.warning("refused %s", line[:200])
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            writer.close()
            return
        try:
            up_reader, up_writer = await asyncio.wait_for(asyncio.open_connection(*target), 15)
        except (TimeoutError, OSError):
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            writer.close()
            return
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()
        await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))

    return handle


async def serve(port: int, allowed: frozenset[str]) -> None:
    server = await asyncio.start_server(handler(allowed), "0.0.0.0", port)  # noqa: S104
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=3128)
    parser.add_argument("--sources", type=Path, default=DEFAULT_SOURCES)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve(args.port, load_allowed(args.sources)))
