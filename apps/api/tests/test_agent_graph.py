"""The agent loop with a scripted model. Covers FR-02, FR-04 and the guardrails in section 18."""

from decimal import Decimal
from typing import Any

import anthropic
import httpx2 as httpx
import pytest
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


def test_the_model_is_told_to_finish_before_the_round_limit(catalog: Catalog) -> None:
    rounds = load_config().tasks["architect_turn"].max_tool_rounds
    search = [reply(tool_use("catalog_search", {"query": "queue"})) for _ in range(rounds - 2)]
    fake = FakeAnthropic(*search, reply(text("Here is where it stands.")))
    result, _ = turn(catalog, fake)
    assert result.stopped is None
    last = fake.requests[-1]["messages"][-1]["content"]
    assert last[0]["type"] == "tool_result" and "2 tool rounds" in last[-1]["text"]
    assert len(fake.requests[-2]["messages"][-1]["content"]) == 1  # not a round earlier


UNMET = {"patch": [{"key": "availability_target_pct", "value": "99.999"}]}


def test_a_missed_target_is_stated_even_when_the_model_leaves_it_out(catalog: Catalog) -> None:
    fake = FakeAnthropic(
        reply(tool_use("ir_set_requirements", UNMET), tool_use("ir_apply_pattern", APPLY, "t2")),
        reply(text("The design is ready.")),
    )
    result, events = turn(catalog, fake)
    assert result.text.startswith("The design is ready.")
    assert "target of 99.999%" in result.text and "not met" in result.text
    assert shown(events) == result.text


def test_a_reply_that_admits_the_missed_target_is_left_alone(catalog: Catalog) -> None:
    said = "The design does not meet the availability target."
    fake = FakeAnthropic(
        reply(tool_use("ir_set_requirements", UNMET), tool_use("ir_apply_pattern", APPLY, "t2")),
        reply(text(said)),
    )
    assert turn(catalog, fake)[0].text == said


BAD = {"pattern_id": "static_site", "params": [{"key": "primary_region", "value": "au_east"}]}


def test_a_design_that_was_not_built_is_not_claimed(catalog: Catalog) -> None:
    fake = FakeAnthropic(
        reply(tool_use("ir_apply_pattern", BAD)),
        reply(text("I built a static site.")),
        reply(tool_use("ir_apply_pattern", APPLY)),
        reply(text("Now it is built.")),
    )
    result, events = turn(catalog, fake)
    assert result.text == shown(events) == "Now it is built."
    note = fake.requests[2]["messages"][-1]["content"]
    assert "added nothing" in note and "primary_region" in note


def test_a_second_unbuilt_design_is_reported_by_the_app(catalog: Catalog) -> None:
    fake = FakeAnthropic(
        reply(tool_use("ir_apply_pattern", BAD)),
        reply(text("I built a static site.")),
        reply(text("It is built.")),
    )
    result, _ = turn(catalog, fake)
    assert result.text.endswith("No components were added to the design in this turn.")


def test_an_empty_reply_is_asked_for_again_and_never_shown_blank(catalog: Catalog) -> None:
    fake = FakeAnthropic(reply(text("")), reply(text("What does it do?")))
    assert turn(catalog, fake)[0].text == "What does it do?"
    blank_twice = FakeAnthropic(reply(text("")), reply(text(" ")))
    assert "no answer" in turn(catalog, blank_twice)[0].text


def test_the_request_is_repeated_once_when_the_first_components_arrive(catalog: Catalog) -> None:
    fake = FakeAnthropic(
        reply(tool_use("ir_apply_pattern", APPLY)),
        reply(tool_use("engine_get_review", {})),
        reply(text("Done.")),
    )
    turn(catalog, fake, "a static site with a data warehouse")
    first, second = (r["messages"][-1]["content"] for r in fake.requests[1:])
    assert "named" in first[-1]["text"] and len(second) == 1


def test_provider_error_text_is_not_shown_to_the_user(
    catalog: Catalog, caplog: pytest.LogCaptureFixture
) -> None:
    request = httpx.Request("POST", "https://example.com")
    response = httpx.Response(400, request=request)
    refused = anthropic.BadRequestError("Function id 948fe171", response=response, body=None)
    result, _ = turn(catalog, FakeAnthropic(refused))
    # The provider's text is kept in the server log only (llm/client.py _translate).
    assert result.stopped == "error" and "948fe171" not in (result.message or "")
    assert "948fe171" in caplog.text
    assert "948fe171" not in result.text and "Nothing was changed" in result.text


@pytest.mark.parametrize(
    ("message", "asked"),
    [
        ("Why not use containers instead of servers?", True),
        ("Should I just delete the backups?", True),
        ("What if we drop to one zone?", True),
        ("What am I doing wrong?", False),
        ("Add a queue", False),
        ("Suggest something for search", False),
    ],
)
def test_a_what_if_question_is_recognised(message: str, asked: bool) -> None:
    from cloudforge.agent.graph import _WHAT_IF

    assert bool(_WHAT_IF.search(message)) is asked


def test_an_unmeasured_what_if_answer_is_sent_back_once(catalog: Catalog) -> None:
    from cloudforge.agent.patterns import pattern_ops
    from cloudforge.ir.ops import apply_ops

    ir = apply_ops(blank(), pattern_ops(blank(), catalog, "serverless_api", {}), catalog)
    trial = {"cloud": "aws", "id": "backups", "action": "remove", "kind": "", "props": []}
    fake = FakeAnthropic(
        reply(text("Sure, delete them.")),
        reply(tool_use("engine_try_change", trial)),
        reply(text("Keep them: nothing else restores your data.")),
    )
    events: list[dict[str, Any]] = []
    client = LLMClient(load_config(), fake)
    result = run_turn(client, catalog, ir, [], "Should I delete the backups?", emit=events.append)
    assert "without measuring" in str(fake.requests[1]["messages"][-1])
    assert result.tool_calls == ["engine_try_change"]
    assert result.ops == [] and result.ir == ir
    assert shown(events) == "Keep them: nothing else restores your data."
