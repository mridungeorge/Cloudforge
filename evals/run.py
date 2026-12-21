"""Run the golden interviews.

offline  replay each case's reference tool calls through the real agent loop and graders.
         It checks the harness, the tools and the patterns. It says nothing about the model.
live     send each case to the configured model. This costs money and needs credentials.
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
from cloudforge.agent.graph import TurnResult, run_turn  # noqa: E402
from cloudforge.assist.judge import judge  # noqa: E402
from cloudforge.catalog.loader import Catalog, load_catalog  # noqa: E402
from cloudforge.engines_api import price_book  # noqa: E402
from cloudforge.ir.models import ArchitectureIR, Placement, Project  # noqa: E402
from cloudforge.llm.client import LLMClient, LLMError, credentials_available  # noqa: E402
from cloudforge.llm.config import load_config  # noqa: E402
from graders import Outcome, grade  # noqa: E402
from record import record, safe  # noqa: E402
from scripted_model import FakeAnthropic, reply, text, tool_use  # noqa: E402

TARGET_PASSES = 18
JUDGE_TARGET = Decimal("4.0")  # explanation quality, of 5


def engine_facts(ir: ArchitectureIR, catalog: Catalog) -> list[str]:
    """What the engines say about the final design: the judge checks the reply against these."""
    from cloudforge.review.engine import evaluate_design

    cost, availability, review = evaluate_design(ir, catalog, price_book(ir, catalog))
    facts = [f"availability: {availability.model_dump_json()}"]
    if cost is not None:
        facts.append(f"cost: {cost.model_dump_json()}")
    facts += [f"finding: {f.severity} {f.lens} {f.title}" for f in review.findings]
    return facts


def explanation_score(
    case: dict[str, Any], outcome: Outcome, catalog: Catalog, llm: LLMClient
) -> tuple[int, Decimal]:
    """eval_judge's 1 to 5 score for the last reply: trade-offs stated, plain language, no
    invented facts (brief section 18)."""
    verdict = judge(
        llm, case["turns"][-1], engine_facts(outcome.ir, catalog), outcome.turns[-1].text
    )
    return verdict.score, verdict.turn.cost_usd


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


def _progress(model: str, prompt_version: str) -> Path:
    return ROOT / "evals" / "results" / f"{model.replace('/', '_')}_{prompt_version}.progress.jsonl"


def evaluate(live: bool, only: str | None = None, resume: bool = False) -> dict[str, Any]:
    """Live runs record each finished case, so a stopped run can go on with ``resume``. Only
    cases recorded with the same model, prompt and catalog versions are reused."""
    catalog = load_catalog(ROOT / "packages" / "catalog")
    client = LLMClient(load_config()) if live else None
    if client:
        client.verify_models()
    _, prompt_version = load_prompt("architect_turn")
    model = (client.config if client else load_config()).tasks["architect_turn"].model
    stamp = {"model": model, "prompt_version": prompt_version, "catalog_version": catalog.version}
    progress = _progress(model, prompt_version) if live else None
    done: dict[str, dict[str, Any]] = {}
    if progress and resume and progress.exists():
        for line in progress.read_text("utf-8").splitlines():
            row = json.loads(line)
            if all(row.get(k) == v for k, v in stamp.items()):
                done[row["id"]] = {
                    k: row.get(k) for k in ("id", "failures", "cost_usd", "judge_score")
                }
    elif progress and not only:
        progress.unlink(missing_ok=True)
    results = []
    for case in load_cases():
        if only and case["id"] != only:
            continue
        if case["id"] in done:
            result = done[case["id"]]
        else:
            outcome = run_case(case, catalog, client)
            failures = grade(case["expect"], outcome, catalog)
            cost = sum(t.cost_usd for t in outcome.turns)
            result = {"id": case["id"], "failures": failures, "cost_usd": str(cost)}
            if client:
                try:
                    score, judge_cost = explanation_score(case, outcome, catalog, client)
                except LLMError as error:  # the checks above still count
                    print(f"      not judged: {error}")
                    score, judge_cost = None, error.cost_usd
                result |= {"judge_score": score, "cost_usd": str(cost + judge_cost)}
            if progress:
                progress.parent.mkdir(exist_ok=True)
                with progress.open("a", encoding="utf-8") as file:
                    file.write(json.dumps(result | stamp) + "\n")
        results.append(result)
        print(f"{'pass' if not result['failures'] else 'FAIL'}  {case['id']}", flush=True)
        for failure in result["failures"]:
            print(f"      {failure}")
    if progress and not only:  # a single case leaves the record for a later full run
        progress.unlink(missing_ok=True)
    scores = [r["judge_score"] for r in results if r.get("judge_score") is not None]
    average = (Decimal(sum(scores)) / len(scores)).quantize(Decimal("0.01")) if scores else None
    return {
        "mode": "live" if live else "offline",
        "at": datetime.now(UTC).isoformat(),
        **stamp,
        "passed": sum(not r["failures"] for r in results),
        "total": len(results),
        "target": min(TARGET_PASSES, len(results)),
        "judge_average": str(average) if average is not None else None,
        "judge_target": str(JUDGE_TARGET),
        "cases": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="call the model (costs money)")
    parser.add_argument("--only", help="run one case id")
    parser.add_argument("--resume", action="store_true", help="keep cases a stopped run finished")
    args = parser.parse_args()
    if args.live and not credentials_available():
        print(
            "No model credentials: set ANTHROPIC_API_KEY or NVIDIA_API_KEY to run the live evals."
        )
        return 2
    report = evaluate(args.live, args.only, args.resume)
    print(f"\n{report['passed']}/{report['total']} passed ({report['mode']})")
    if args.live:
        average = report["judge_average"]
        print(f"explanation quality {average or 'not graded'} of 5 (target {JUDGE_TARGET})")
        if not args.only:
            name = f"{safe(report['model'])}_{safe(report['prompt_version'])}.json"
            record("golden", report, name)
        judged = average is not None and Decimal(average) >= JUDGE_TARGET
        return 0 if report["passed"] >= report["target"] and judged else 1
    print("MODEL TARGETS NOT MEASURED: the offline replay checks the harness only.")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
