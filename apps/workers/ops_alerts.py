"""Checks the model-operations alerts from brief section 18 and tells someone (NFR-15).

The operations page shows alerts to whoever opens it; this sends them. It reads the last day of
llm_calls and the eval history, and when an alert fires it posts one JSON message
({"text": ...}, the shape Slack and Teams incoming webhooks accept) to OPS_ALERT_WEBHOOK_URL and
exits 1, so the scheduled job also fails and GitHub notifies the repository's watchers.

    python apps/workers/ops_alerts.py [--hours 24]
"""

import argparse
import json
import os
import sys
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from cloudforge.assist_api import _eval_history, _latest_evals  # noqa: E402
from cloudforge.metrics import summarise  # noqa: E402
from cloudforge.projects_store import get_store  # noqa: E402


def check(hours: int) -> dict[str, Any]:
    since = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
    return summarise(get_store().calls_since(since), _latest_evals(), _eval_history())


def send(url: str, alerts: list[str], hours: int) -> None:
    lines = "\n".join(f"- {a}" for a in alerts)
    body = json.dumps({"text": f"CloudForge model alerts, last {hours} h:\n{lines}"}).encode()
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 (an https setting)
        response.read()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hours", type=int, default=24)
    args = parser.parse_args()
    # Without a production store, get_store() opens an empty local file and every check passes.
    # In a scheduled job that would report "no alerts" for ever, so it stops instead.
    stores = ("SUPABASE_URL", "CLOUDFORGE_DATABASE_URL", "CLOUDFORGE_DB")
    if os.environ.get("GITHUB_ACTIONS") == "true" and not any(os.environ.get(n) for n in stores):
        print(
            "no production store is configured (SUPABASE_URL or CLOUDFORGE_DATABASE_URL), "
            "so there is nothing to check",
            file=sys.stderr,
        )
        return 2
    found = check(args.hours)
    alerts: list[str] = found["alerts"]
    if not alerts:
        print(f"no alerts in the last {args.hours} h ({found['calls']} calls)")
        return 0
    print("\n".join(alerts))
    url = os.environ.get("OPS_ALERT_WEBHOOK_URL", "")
    if url.startswith("https://"):
        send(url, alerts, args.hours)
    elif url:
        print("OPS_ALERT_WEBHOOK_URL must be an https address; nothing sent", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
