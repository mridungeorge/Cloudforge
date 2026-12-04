"""Grade research_extract: the figures kept must be the labelled ones (precision 95%).

offline  replay each case's labelled answer (and its wrong answer, which code must drop).
         It checks the harness and the code-side rules. It says nothing about the model.
live     ask the configured model. This costs money and needs credentials.
"""

import argparse
import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
for part in ("apps/api", "evals"):
    sys.path.insert(0, str(ROOT / part))

from cloudforge.agent.context import load_prompt  # noqa: E402
from cloudforge.llm.client import LLMClient, credentials_available  # noqa: E402
from cloudforge.llm.config import load_config  # noqa: E402
from cloudforge.research.extract import extract  # noqa: E402
from cloudforge.research.sources import Service, Source  # noqa: E402
from record import record  # noqa: E402
from scripted_model import FakeAnthropic, reply, text  # noqa: E402

TARGET_PRECISION = Decimal("0.95")
CASES = ROOT / "evals" / "research" / "cases.yaml"


def load_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = yaml.safe_load(CASES.read_text("utf-8"))
    return cases


def source(case: dict[str, Any]) -> Source:
    services = tuple(Service(s["key"], "0", s["basis"], s["applies"]) for s in case["services"])
    return Source(case["id"], "https://example.com/sla", "sla", services=services)


def body(case: dict[str, Any]) -> bytes:
    if "file" in case:
        return (CASES.parent / str(case["file"])).read_bytes()
    return str(case["page"]).encode("utf-8")


def scripted(case: dict[str, Any]) -> LLMClient:
    answers = [{"service": f["service"], "quote": f["quote"]} for f in case["expect"]]
    if wrong := case.get("wrong_answer"):
        answers.append(wrong)
    fake = FakeAnthropic(reply(text(json.dumps({"facts": answers}))))
    return LLMClient(load_config(), client=fake)


def run(live: bool) -> dict[str, Any]:
    right = kept = wanted = 0
    failures: list[str] = []
    client = LLMClient(load_config()) if live else None
    for case in load_cases():
        result = extract(client or scripted(case), source(case), body(case))
        got = {(f.service, f.value) for f in result.facts}
        want = {(f["service"], Decimal(f["pct"])) for f in case["expect"]}
        right += len(got & want)
        kept += len(got)
        wanted += len(want)
        if got != want:
            failures.append(f"{case['id']}: expected {sorted(want)}, kept {sorted(got)}")
    precision = Decimal(right) / Decimal(kept) if kept else Decimal(0)
    recall = Decimal(right) / Decimal(wanted) if wanted else Decimal(0)
    return {
        "mode": "live" if live else "offline",
        "cases": len(load_cases()),
        "precision": f"{precision:.3f}",
        "recall": f"{recall:.3f}",
        "passed": precision >= TARGET_PRECISION,
        "failures": failures,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="ask the real model (costs money)")
    args = parser.parse_args()
    if args.live and not credentials_available():
        print("no model credentials: set ANTHROPIC_API_KEY or NVIDIA_API_KEY", file=sys.stderr)
        return 2
    report = run(args.live)
    print(json.dumps(report, indent=2))
    if args.live:
        _, prompt_version = load_prompt("research_extract")
        right = report["cases"] - len(report["failures"])
        record(
            "research",
            report
            | {
                "at": datetime.now(UTC).isoformat(),
                "model": load_config().tasks["research_extract"].model,
                "prompt_version": prompt_version,
                "passed": right,
                "total": report["cases"],
            },
        )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
