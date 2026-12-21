"""Conversation history past 60,000 tokens is summarised (brief section 16)."""

from cloudforge.agent.history import HISTORY_TOKENS, estimate_tokens, fit_history


def turns(count: int, size: int) -> list[tuple[str, str]]:
    return [
        ("user" if i % 2 == 0 else "assistant", f"message {i} " + "x" * size) for i in range(count)
    ]


def total(messages: list[dict[str, str]]) -> int:
    return sum(estimate_tokens(m["content"]) for m in messages)


def test_a_short_conversation_is_replayed_whole() -> None:
    history = turns(6, 100)
    messages = fit_history(history)
    assert [m["content"] for m in messages] == [t for _, t in history]
    assert messages[0]["role"] == "user"


def test_a_leading_assistant_message_is_skipped() -> None:
    messages = fit_history([("assistant", "hello"), ("user", "hi")])
    assert messages == [{"role": "user", "content": "hi"}]


def test_a_long_conversation_is_summarised_under_the_limit() -> None:
    history = turns(30, 20_000)  # about 150,000 tokens
    messages = fit_history(history)
    assert total(messages) <= HISTORY_TOKENS
    assert messages[0]["role"] == "user"
    assert messages[-1]["content"] == history[-1][1]
    first = messages[0]["content"]
    assert first.startswith("<earlier_conversation>")
    # Messages this long are pasted documents: the summary keeps their size, not their words.
    assert "pasted a document of 20," in first and "message 0" not in first
    assert "The design is the record" in first


def test_the_message_cap_also_summarises() -> None:
    history = turns(60, 10)
    messages = fit_history(history)
    assert len(messages) <= 40
    assert messages[0]["content"].startswith("<earlier_conversation>")
