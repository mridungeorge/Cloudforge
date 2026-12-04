"""Run the golden interviews.

offline  replay each case's reference tool calls through the real agent loop and graders.
         It checks the harness, the tools and the patterns. It says nothing about the model.
live     send each case to the configured model. This costs money and needs credentials.
"""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
for part in ("apps/api", "evals"):
    sys.path.insert(0, str(ROOT / part))

from cloudforge.agent.context import load_prompt  # noqa: E402
from cloudforge.agent.graph import TurnResult, run_turn  # noqa: E402
from cloudforge.catalog.loader import Catalog, load_catalog  # noqa: E402
from cloudforge.ir.models import ArchitectureIR, Placement, Project  # noqa: E402
from cloudforge.llm.client import LLMClient, credentials_available  # noqa: E402
from cloudforge.llm.config import load_config  # noqa: E402
from graders import Outcome, grade  # noqa: E402
from scripted_model import FakeAnthropic, reply, text, tool_use  # noqa: E402

TARGET_PASSES = 18


def load_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = yaml.safe_load(
        (ROOT / "evals" / "golden_interviews.yaml").read_text("utf-8")
    )
    return cases


def blank() -> ArchitectureIR:
    return ArchitectureIR(
        schema_version="1.0",
        project=Project(name="eval", environment="prod", owner="eval"),
        placement=Placement(primary_region="au_east"),
    )


def _pairs(values: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {"key": k, "value": v if isinstance(v, str) else json.dumps(v)} for k, v in values.items()
    ]


def _call(step: str, value: Any) -> tuple[str, dict[str, Any]]:
    match step:
        case "requirements" | "placement":
            return f"ir_set_{step}", {"patch": _pairs(value)}
        case "apply":
            spec: dict[str, Any] = {"pattern": value} if isinstance(value, str) else value
            return "ir_apply_pattern", {
                "pattern_id": spec["pattern"],
                "params": _pairs(spec.get("params", {})),
            }
        case "add":
            return "ir_add_node", {"parent": "", "props": []} | value
        case "remove":
            return "ir_remove_node", {"id": value}
        case "connect":
            source, target, protocol, port = value
            return "ir_connect", {
                "source": source,
                "target": target,
                "protocol": protocol,
                "port": port,
                "exposure": "private",
                "data_gb_month": 0,
            }
        case "decision":
            return "ir_record_decision", {"alternatives": []} | value
    raise ValueError(f"unknown reference step {step}")


def _script(steps: list[dict[str, Any]]) -> FakeAnthropic:
    calls: list[Any] = []
    said = "Done."
    for step in steps:
        name, value = next(iter(step.items()))
        if name == "say":
            said = value
        else:
            tool, tool_input = _call(name, value)
            calls.append(tool_use(tool, tool_input, f"t{len(calls)}"))
    replies = ([reply(*calls)] if calls else []) + [reply(text(said))]
    return FakeAnthropic(*replies)


def run_case(case: dict[str, Any], catalog: Catalog, client: LLMClient | None) -> Outcome:
    """``client`` is None for the offline replay."""
    ir = blank()
    history: list[tuple[str, str]] = []
    turns: list[TurnResult] = []
    references = case.get("reference_turns") or [case.get("reference", [])]
    for index, message in enumerate(case["turns"]):
        llm = client or LLMClient(load_config(), _script(references[index]))
        result = run_turn(llm, catalog, ir, history, message)
        ir = result.ir
        history += [("user", message), ("assistant", result.text)]
        turns.append(result)
    return Outcome(ir=ir, turns=turns)


def evaluate(live: bool, only: str | None = None) -> dict[str, Any]:
    catalog = load_catalog(ROOT / "packages" / "catalog")
    client = LLMClient(load_config()) if live else None
    if client:
        client.verify_models()
    results = []
    for case in load_cases():
        if only and case["id"] != only:
            continue
        outcome = run_case(case, catalog, client)
        failures = grade(case["expect"], outcome, catalog)
        cost = sum(t.cost_usd for t in outcome.turns)
        results.append({"id": case["id"], "failures": failures, "cost_usd": str(cost)})
        print(f"{'pass' if not failures else 'FAIL'}  {case['id']}", flush=True)
        for failure in failures:
            print(f"      {failure}")
    _, prompt_version = load_prompt("architect_turn")
    return {
        "mode": "live" if live else "offline",
        "at": datetime.now(UTC).isoformat(),
        "model": (client.config if client else load_config()).tasks["architect_turn"].model,
        "prompt_version": prompt_version,
        "catalog_version": catalog.version,
        "passed": sum(not r["failures"] for r in results),
        "total": len(results),
        "cases": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="call the model (costs money)")
    parser.add_argument("--only", help="run one case id")
    args = parser.parse_args()
    if args.live and not credentials_available():
        print(
            "No model credentials: set ANTHROPIC_API_KEY or NVIDIA_API_KEY to run the live evals."
        )
        return 2
    report = evaluate(args.live, args.only)
    print(f"\n{report['passed']}/{report['total']} passed ({report['mode']})")
    if args.live:
        target = ROOT / "evals" / "results"
        target.mkdir(exist_ok=True)
        name = f"{report['model'].replace('/', '_')}_{report['prompt_version']}.json"
        (target / name).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        return 0 if report["passed"] >= min(TARGET_PASSES, report["total"]) else 1
    print("MODEL TARGETS NOT MEASURED: the offline replay checks the harness only.")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
