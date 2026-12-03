"""The agent loop with a scripted model. Covers FR-02, FR-04 and the guardrails in section 18."""

from decimal import Decimal
from typing import Any

from cloudforge.agent.graph import run_turn
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR, Placement, Project
from cloudforge.llm.client import LLMClient
from cloudforge.llm.config import load_config
from scripted_model import FakeAnthropic, reply, text, tool_use

APPLY = {"pattern_id": "static_site", "params": []}


def blank() -> ArchitectureIR:
    return ArchitectureIR(
        schema_version="1.0",
        project=Project(name="t", environment="prod", owner="me"),
        placement=Placement(primary_region="au_east"),
    )


def turn(catalog: Catalog, fake: FakeAnthropic, message: str = "a static site", **kw: Any):  # type: ignore[no-untyped-def]
    events: list[dict[str, Any]] = []
    config = kw.pop("config", load_config())
    result = run_turn(LLMClient(config, fake), catalog, blank(), [], message, emit=events.append)
    return result, events


def shown(events: list[dict[str, Any]]) -> str:
    out = ""
    for event in events:
        if event["type"] == "reset":
            out = ""
        elif event["type"] == "text":
            out += event["delta"]
    return out


def test_tools_edit_the_design(catalog: Catalog) -> None:
    fake = FakeAnthropic(
        reply(text("Building it. "), tool_use("ir_apply_pattern", APPLY)),
        reply(text("Done. You have a CDN in front of a static site.")),
    )
    result, events = turn(catalog, fake)
    assert [n.id for n in result.ir.nodes] == ["dns", "cdn", "site"]
    assert result.ops and "added site (static_site)" in result.changes
    assert (
        result.text
        == shown(events)
        == "Building it. Done. You have a CDN in front of a static site."
    )
    assert {"type": "tool", "name": "ir_apply_pattern", "ok": True} in events
    assert len(result.calls) == 2 and result.cost_usd == Decimal("0.0028")
    assert result.tool_calls_valid == [True]
    # The history within a turn only grows, and the tool result answers the tool call.
    first, second = fake.requests
    assert second["messages"][: len(first["messages"])] == first["messages"]
    assert second["messages"][-1]["content"][0]["tool_use_id"] == "t1"


def test_prompt_prefix_is_stable_and_the_design_comes_after_it(catalog: Catalog) -> None:
    fake = FakeAnthropic(reply(text("What does it do?")), reply(text("What does it do?")))
    turn(catalog, fake, "hello")
    turn(catalog, fake, "something else")
    one, two = fake.requests
    assert one["system"] == two["system"] and one["tools"] == two["tools"]
    assert one["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert one["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert "<design>" in one["messages"][-1]["content"][0]["text"]
    assert "hello" in one["messages"][-1]["content"][1]["text"]


def test_a_bad_tool_call_is_returned_to_the_model(catalog: Catalog) -> None:
    fake = FakeAnthropic(
        reply(tool_use("ir_remove_node", {"id": "ghost"})),
        reply(text("That node does not exist.")),
    )
    result, _ = turn(catalog, fake)
    answer = fake.requests[1]["messages"][-1]["content"][0]
    assert answer["is_error"] is True and "ghost" in answer["content"]
    assert result.ops == []


def test_invented_numbers_are_regenerated_once(catalog: Catalog) -> None:
    fake = FakeAnthropic(
        reply(text("This costs about $4,200 a month.")),
        reply(text("I have not priced it yet.")),
    )
    result, events = turn(catalog, fake)
    assert result.text == "I have not priced it yet."
    assert "4,200" not in "".join(str(e) for e in events)  # never shown, even briefly
    assert "$4,200" in fake.requests[1]["messages"][-1]["content"]


def test_a_second_failure_shows_the_engine_summary(catalog: Catalog) -> None:
    fake = FakeAnthropic(reply(text("$4,200.")), reply(text("$4,300.")))
    result, events = turn(catalog, fake)
    assert "$4,2" not in result.text and "$4,3" not in result.text
    assert result.text.startswith("I could not verify")
    assert shown(events) == result.text


def test_the_user_may_be_quoted(catalog: Catalog) -> None:
    fake = FakeAnthropic(reply(text("Your budget of $900 is noted.")))
    result, _ = turn(catalog, fake, "budget is $900 a month")
    assert result.text == "Your budget of $900 is noted."


def test_tool_round_limit(catalog: Catalog) -> None:
    rounds = load_config().tasks["architect_turn"].max_tool_rounds
    fake = FakeAnthropic(
        *[reply(tool_use("catalog_search", {"query": "queue"})) for _ in range(rounds)]
    )
    result, events = turn(catalog, fake)
    assert len(fake.requests) == rounds
    assert result.stopped == "tool_rounds"
    assert "limit" in shown(events)


def test_turn_budget(catalog: Catalog) -> None:
    fake = FakeAnthropic(
        reply(tool_use("ir_apply_pattern", APPLY), input_tokens=200_000),
    )
    result, _ = turn(catalog, fake)
    assert result.stopped == "budget" and len(fake.requests) == 1
    assert result.ops  # the work already done is kept and reported
    assert "added cdn" in result.text


def test_refusal_changes_nothing(catalog: Catalog) -> None:
    fake = FakeAnthropic(
        reply(tool_use("ir_apply_pattern", APPLY)),
        reply(text("no"), stop_reason="refusal"),
    )
    result, _ = turn(catalog, fake)
    assert result.stopped == "refusal" and result.ops == [] and result.ir == blank()
    assert result.cost_usd > 0
