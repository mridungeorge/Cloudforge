"""Research worker (brief section 16).

    python apps/workers/research_worker.py run      read every source, open review items
    python apps/workers/research_worker.py run --every 24
                                                    the same, then again every 24 hours
    python apps/workers/research_worker.py list     show items waiting for review
    python apps/workers/research_worker.py apply    write approved SLA changes into the catalog

`run` never edits the catalog. People approve items in the app (or with `decide`), then `apply`
writes them. After `apply`, bump packages/catalog/VERSION and run make golden.
The queue is CLOUDFORGE_RESEARCH_DB (default .data/research.db).
"""

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from cloudforge.llm.client import LLMClient, credentials_available  # noqa: E402
from cloudforge.llm.config import load_config  # noqa: E402
from cloudforge.research.apply import ApplyError, apply_approved  # noqa: E402
from cloudforge.research.fetch import Fetcher  # noqa: E402
from cloudforge.research.queue import Queue  # noqa: E402
from cloudforge.research.run import run  # noqa: E402
from cloudforge.research.sources import load_settings  # noqa: E402
from cloudforge.research_api import queue_path  # noqa: E402

CATALOG = ROOT / "packages" / "catalog"


def one_pass(queue: Queue, only: str | None) -> int:
    settings = load_settings(CATALOG)
    sources = tuple(s for s in settings.sources if not only or s.id == only)
    client = LLMClient(load_config()) if credentials_available() else None
    fetcher = Fetcher(settings, queue_path().parent / "research-raw")
    report = run(sources, fetcher, queue, client)
    print(f"checked {report.checked}, unchanged {report.unchanged}", flush=True)
    for line in report.unreachable + report.errors + report.rejected:
        print(f"  {line}")
    for review in report.opened:
        change = f"{review.service} {review.old} -> {review.new}"
        print(f"  review {review.id[:8]}: {review.kind} {change}", flush=True)
    return 2 if report.opened else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    go = commands.add_parser("run")
    go.add_argument("--source", help="only this source id")
    go.add_argument(
        "--every", type=float, metavar="HOURS", help="keep running, one pass every HOURS hours"
    )
    commands.add_parser("list")
    commands.add_parser("apply")
    decide = commands.add_parser("decide", help="approve or reject from the command line")
    decide.add_argument("review_id")
    decide.add_argument("decision", choices=["approve", "reject"])
    decide.add_argument("--reviewer", required=True, help="who decided, for the record")
    args = parser.parse_args()
    queue = Queue(queue_path())

    if args.command == "run":
        if args.every is None:
            return one_pass(queue, args.source)
        if args.every < 1:
            parser.error("--every must be at least 1 hour")
        while True:  # the schedule lives in the worker's own container (research.compose.yaml)
            one_pass(queue, args.source)
            time.sleep(args.every * 3600)
    if args.command == "list":
        for review in queue.list("pending"):
            change = f"{review.service:22} {review.old} -> {review.new}"
            print(f"{review.id}  {review.kind:12} {review.cloud:6} {change}")
            print(f"    {review.url}")
            print(f'    "{review.quote}"')
        return 0
    if args.command == "decide":
        review = queue.decide(args.review_id, args.decision == "approve", args.reviewer)
        print(f"{review.id}: {review.status}")
        return 0
    try:
        applied = apply_approved(queue, CATALOG)
    except ApplyError as error:
        print(error, file=sys.stderr)
        return 1
    for item in applied:
        change = f"{item.service} {item.old} -> {item.new}"
        print(f"{item.file.name}: {change} (review {item.review_id[:8]})")
    if applied:
        print("Now bump packages/catalog/VERSION and run make golden.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
