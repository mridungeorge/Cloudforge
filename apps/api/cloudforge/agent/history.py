"""Which earlier messages the architect sees (brief section 16).

Only the text of earlier messages is replayed. Past 60,000 tokens, or 40 messages, the oldest
are summarised in code: the design already records every decision, so the summary only lists
what the user asked for. No model call is made.
"""

from collections.abc import Sequence

HISTORY_TOKENS = 60_000
HISTORY_MESSAGES = 40
CHARS_PER_TOKEN = 4  # a conservative estimate for English text; no API call is made to count
REQUEST_CHARS = 200  # how much of each earlier request the summary keeps
SUMMARY_TOKENS = 4_000  # room kept for the summary itself
PASTED_CHARS = 1500  # the same threshold as agent.graph.PASTED_CHARS, which imports this module


def estimate_tokens(text: str) -> int:
    return -(-len(text) // CHARS_PER_TOKEN)


def _summary(dropped: Sequence[tuple[str, str]]) -> str:
    # A pasted document is data, not a request, so only its size is kept (audit X-62694527ee).
    asked = [
        f"(pasted a document of {len(text):,} characters)"
        if len(text) >= PASTED_CHARS
        else " ".join(text.split())[:REQUEST_CHARS]
        for author, text in dropped
        if author == "user"
    ]
    lines = [f"- {a}" for a in asked]
    while lines and estimate_tokens("\n".join(lines)) > SUMMARY_TOKENS:
        lines.pop(0)  # keep the most recent requests when even the list is too long
    return (
        "<earlier_conversation>\n"
        f"{len(dropped)} earlier messages are not shown. The design is the record of what was "
        "decided; these were the user's requests, oldest first:\n" + "\n".join(lines) + "\n"
        "</earlier_conversation>\n\n"
    )


def fit_history(history: Sequence[tuple[str, str]]) -> list[dict[str, str]]:
    """Messages to replay, newest kept whole, under the token and message limits."""
    budget = HISTORY_TOKENS - SUMMARY_TOKENS
    start = len(history)
    used = 0
    for index in range(len(history) - 1, -1, -1):
        cost = estimate_tokens(history[index][1])
        if used + cost > budget or len(history) - index > HISTORY_MESSAGES:
            break
        used += cost
        start = index
    while start < len(history) and history[start][0] != "user":
        start += 1  # the replay must open with the user
    kept = [{"role": a, "content": t} for a, t in history[start:]]
    dropped = [h for h in history[:start] if h[1]]
    if dropped and any(a == "user" for a, _ in dropped) and kept:
        kept[0]["content"] = _summary(dropped) + kept[0]["content"]
    return kept
