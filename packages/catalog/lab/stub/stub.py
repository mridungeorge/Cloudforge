"""CloudForge lab stub: stands in for one compute or edge component of a design.

Configuration comes from the environment, written by the lab generator:
  STUB_NAME     the component id
  STUB_DEPS     JSON list of what it calls: http, postgres, document, cache, queue, topic,
                objects or secret
  STUB_CONSUME  JSON list of queues and topics it reads from
  STUB_ROLE     "objects" makes it an in-memory object store instead: PUT /bucket,
                PUT and GET /bucket/key, path style, no signing. A small subset of the S3
                API for wiring tests only.
Passwords are read from environment variables named in each dependency.

  GET /health   200 when the process is up
  GET /probe    calls every dependency for real and reports each result (200 or 503),
                including whether each queue or topic it reads is connected
  GET /         forwards to the first downstream component, or answers 200
  GET /metrics  Prometheus counters

`python stub.py probe [url]` probes a running stub and exits 1 on failure.
Replace the image with your own: keep port 8080 and the /health path.
"""

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

NAME = os.environ.get("STUB_NAME", "stub")
PORT = 8080
TIMEOUT = 3.0
MAX_DEPTH = 10
ROLE = os.environ.get("STUB_ROLE", "")
OBJECT_LIMIT = 64 * 1024 * 1024
_store: dict[str, dict[str, bytes]] = {}

_lock = threading.Lock()
_consuming: dict[str, str] = {}  # source id -> "" when connected, else the last error
_counts: dict[str, float] = {
    "requests_total": 0,
    "probe_failures_total": 0,
    "request_seconds_sum": 0.0,
    "messages_consumed_total": 0,
}


def _count(key: str, amount: float = 1) -> None:
    with _lock:
        _counts[key] += amount


def _password(dep: dict[str, Any]) -> str:
    return os.environ.get(dep.get("password_env", ""), "")


class Downstream(Exception):
    """A component further along the path failed its probe."""

    def __init__(self, message: str, checks: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.checks = checks


def _http(dep: dict[str, Any], depth: int) -> tuple[str, list[dict[str, Any]]]:
    """Probe the next component; its own checks come back nested in the report."""
    request = urllib.request.Request(
        dep["url"] + "/probe", headers={"x-probe-depth": str(depth + 1)}
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT * 4) as response:
            body = json.loads(response.read())
    except urllib.error.HTTPError as error:
        body = json.loads(error.read() or b"{}")
        failed = [c["id"] for c in body.get("checks", []) if not c["ok"]]
        message = f"{dep['id']} answered {error.code}; failing: {failed}"
        raise Downstream(message, body.get("checks", [])) from error
    return f"{len(body.get('checks', []))} checks passed", body.get("checks", [])


def _postgres(dep: dict[str, Any], document: bool = False) -> str:
    import psycopg

    hosts = ",".join(dep["hosts"])
    with psycopg.connect(
        host=hosts,
        port=",".join(["5432"] * len(dep["hosts"])),
        user="postgres",
        dbname="postgres",
        password=_password(dep),
        connect_timeout=int(TIMEOUT),
        target_session_attrs="read-write",
        autocommit=True,
    ) as db:
        if document:
            db.execute("create table if not exists lab_documents (id text primary key, body jsonb)")
            db.execute(
                "insert into lab_documents values (%s, %s) on conflict (id) do update "
                "set body = excluded.body",
                (NAME, json.dumps({"from": NAME, "at": time.time()})),
            )
            (count,) = db.execute("select count(*) from lab_documents").fetchone() or (0,)
        else:
            db.execute(
                "create table if not exists lab_probe (at timestamptz default now(), source text)"
            )
            db.execute("insert into lab_probe (source) values (%s)", (NAME,))
            (count,) = db.execute("select count(*) from lab_probe").fetchone() or (0,)
        return f"wrote a row on {db.info.host}; {count} rows"


def _redis(url: str, dep: dict[str, Any]) -> Any:
    import redis

    return redis.Redis.from_url(
        url, password=_password(dep) or None, socket_timeout=TIMEOUT, socket_connect_timeout=TIMEOUT
    )


def _cache(dep: dict[str, Any]) -> str:
    client = _redis(dep["url"], dep)
    token = uuid.uuid4().hex
    client.set(f"probe:{NAME}", token, ex=60)
    if client.get(f"probe:{NAME}") != token.encode():
        raise RuntimeError("read back a different value")
    return "wrote and read a key"


def _queue(dep: dict[str, Any]) -> str:
    message = json.dumps({"from": NAME, "id": uuid.uuid4().hex})
    depth = _redis(dep["url"], dep).rpush(dep["id"], message)
    return f"queued a message; {depth} waiting"


def _topic(dep: dict[str, Any]) -> str:
    message = json.dumps({"from": NAME, "id": uuid.uuid4().hex})
    receivers = _redis(dep["url"], dep).publish(dep["id"], message)
    # The lab has no broker-side subscriptions, so the publisher delivers to subscribed queues.
    for queue in dep.get("fanout", []):
        _redis(queue["url"], queue).rpush(queue["id"], message)
    return f"published to {receivers} listeners and {len(dep.get('fanout', []))} queues"


def _objects(dep: dict[str, Any]) -> str:
    bucket = dep["url"] + "/" + dep["id"].replace("_", "-")
    body = uuid.uuid4().hex.encode()
    put = urllib.request.Request(bucket, method="PUT")
    try:
        urllib.request.urlopen(put, timeout=TIMEOUT).close()
    except urllib.error.HTTPError as error:
        if error.code != 409:  # the bucket exists already
            raise
    key = f"{bucket}/probe-{NAME}"
    urllib.request.urlopen(
        urllib.request.Request(key, data=body, method="PUT"), timeout=TIMEOUT
    ).close()
    with urllib.request.urlopen(key, timeout=TIMEOUT) as response:
        if response.read() != body:
            raise RuntimeError("read back a different object")
    return "wrote and read an object"


def _secret(dep: dict[str, Any]) -> str:
    if not _password(dep):
        raise RuntimeError("the lab secret is not mounted")
    return "secret is readable"


CHECKS: dict[str, Callable[..., str]] = {
    "postgres": _postgres,
    "document": lambda dep: _postgres(dep, document=True),
    "cache": _cache,
    "queue": _queue,
    "topic": _topic,
    "objects": _objects,
    "secret": _secret,
}


def probe(deps: list[dict[str, Any]], depth: int) -> tuple[bool, list[dict[str, Any]]]:
    results = []
    for dep in deps:
        started = time.monotonic()
        nested: list[dict[str, Any]] = []
        try:
            if dep["kind"] == "http":
                detail, nested = _http(dep, depth)
            else:
                detail = CHECKS[dep["kind"]](dep)
            ok = True
        except Downstream as error:
            detail, nested, ok = str(error)[:300], error.checks, False
        except Exception as error:  # every failure is reported, none stops the others
            detail, ok = f"{type(error).__name__}: {error}"[:300], False
        result = {
            "id": dep["id"],
            "kind": dep["kind"],
            "ok": ok,
            "ms": round((time.monotonic() - started) * 1000),
            "detail": detail,
        }
        if nested:
            result["checks"] = nested
        results.append(result)
    with _lock:
        consuming = dict(_consuming)
    for source, error in consuming.items():
        results.append(
            {
                "id": source,
                "kind": "consume",
                "ok": not error,
                "ms": 0,
                "detail": error or f"reading; {int(_counts['messages_consumed_total'])} consumed",
            }
        )
    return all(r["ok"] for r in results), results


def _consume(source: dict[str, Any]) -> None:
    """Read a queue or topic forever, reconnecting after failures."""
    while True:
        try:
            client = _redis(source["url"], source)
            client.ping()
            with _lock:
                _consuming[source["id"]] = ""
            if source["kind"] == "queue":
                while True:
                    if client.blpop([source["id"]], timeout=1):
                        _count("messages_consumed_total")
            else:
                listener = client.pubsub()
                listener.subscribe(source["id"])
                for message in listener.listen():
                    if message["type"] == "message":
                        _count("messages_consumed_total")
        except Exception as error:
            with _lock:
                _consuming[source["id"]] = f"{type(error).__name__}: {error}"[:300]
            time.sleep(2)


class Handler(BaseHTTPRequestHandler):
    server_version = "cloudforge-lab-stub"
    deps: list[dict[str, Any]] = []

    def _reply(self, status: int, body: Any, kind: str = "application/json") -> None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_PUT(self) -> None:  # noqa: N802
        if ROLE != "objects":
            self._reply(405, {"detail": "not an object store"})
            return
        parts = self.path.split("?")[0].strip("/").split("/", 1)
        body = self.rfile.read(int(self.headers.get("content-length", "0") or 0))
        with _lock:
            used = sum(len(v) for bucket in _store.values() for v in bucket.values())
            if len(parts) == 1:
                status = 409 if parts[0] in _store else 200
                _store.setdefault(parts[0], {})
            elif parts[0] not in _store:
                status = 404
            elif used + len(body) > OBJECT_LIMIT:
                status = 507
            else:
                _store[parts[0]][parts[1]] = body
                status = 200
        self._reply(status, b"", "application/octet-stream")

    def do_GET(self) -> None:  # noqa: N802 - the name http.server expects
        started = time.monotonic()
        path = self.path.split("?")[0]
        if ROLE == "objects" and path not in ("/health", "/metrics"):
            bucket, _, key = path.strip("/").partition("/")
            with _lock:
                found = _store.get(bucket, {}).get(key)
            if found is None:
                self._reply(404, b"", "application/octet-stream")
            else:
                self._reply(200, found, "application/octet-stream")
        elif path == "/health":
            self._reply(200, {"name": NAME, "ok": True})
        elif path == "/probe":
            depth = int(self.headers.get("x-probe-depth", "0") or 0)
            if depth > MAX_DEPTH:
                self._reply(508, {"name": NAME, "ok": False, "detail": "the path loops"})
            else:
                ok, checks = probe(self.deps, depth)
                if not ok:
                    _count("probe_failures_total")
                self._reply(200 if ok else 503, {"name": NAME, "ok": ok, "checks": checks})
        elif path == "/metrics":
            with _lock:
                lines = [
                    f'lab_stub_{key}{{name="{NAME}"}} {value}' for key, value in _counts.items()
                ]
            self._reply(200, ("\n".join(lines) + "\n").encode(), "text/plain; version=0.0.4")
        else:
            downstream = next((d for d in self.deps if d["kind"] == "http"), None)
            status = 200
            if downstream:
                try:
                    with urllib.request.urlopen(downstream["url"] + "/", timeout=TIMEOUT * 2):
                        pass
                except (urllib.error.URLError, TimeoutError):
                    status = 502
            self._reply(status, {"name": NAME, "ok": status == 200})
        _count("requests_total")
        _count("request_seconds_sum", time.monotonic() - started)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass  # one line per request would drown the drill output


def main() -> None:
    if sys.argv[1:2] == ["probe"]:
        url = sys.argv[2] if len(sys.argv) > 2 else f"http://127.0.0.1:{PORT}"
        try:
            with urllib.request.urlopen(url + "/probe", timeout=60) as response:
                body = json.loads(response.read())
        except urllib.error.HTTPError as error:
            body = json.loads(error.read() or b"{}")
        except (urllib.error.URLError, TimeoutError) as error:
            body = {"name": url, "ok": False, "detail": str(error)}
        print(json.dumps(body, indent=2))
        sys.exit(0 if body.get("ok") else 1)
    Handler.deps = json.loads(os.environ.get("STUB_DEPS", "[]"))
    for source in json.loads(os.environ.get("STUB_CONSUME", "[]")):
        _consuming[source["id"]] = "not connected yet"
        threading.Thread(target=_consume, args=(source,), daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()  # noqa: S104


if __name__ == "__main__":
    main()
