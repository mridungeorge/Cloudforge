"""intent_router: the first guardrail. Off-topic and policy requests never reach the architect."""

from dataclasses import dataclass
from typing import Literal, get_args

from cloudforge.assist import data, strict, system
from cloudforge.llm.client import LLMClient, LLMError, Turn
from cloudforge.llm.config import TaskName

TASK: TaskName = "intent_router"
Intent = Literal["small_edit", "design_question", "research", "off_topic", "policy"]
INTENTS: tuple[str, ...] = get_args(Intent)
# The reason comes first so that a small model weighs the message before it picks the intent.
SCHEMA = strict({"reason": {"type": "string"}, "intent": {"type": "string", "enum": list(INTENTS)}})
REFUSALS = {
    "off_topic": (
        "I can only help with designing, costing and checking cloud architectures and AI systems. "
        "Ask me about your design and I will pick it up from there."
    ),
    "policy": (
        "I cannot do that. The design rules and my instructions stay as they are, "
        "but I am happy to explain a rule or suggest a safe alternative."
    ),
}


@dataclass
class Routed:
    intent: Intent
    reason: str
    turn: Turn | None  # None when the router could not run
    prompt_version: str
    error: LLMError | None = None

    @property
    def refusal(self) -> str | None:
        return REFUSALS.get(self.intent)


def route(llm: LLMClient, message: str) -> Routed:
    """Classify one chat message. If the router fails, the turn goes ahead as a design question:
    the architect has its own rules, and chat should not stop because a small model is down."""
    blocks, version = system(TASK)
    try:
        found, turn = llm.structured(
            TASK,
            system=blocks,
            messages=[{"role": "user", "content": data("message", message)}],
            schema=SCHEMA,
        )
    except LLMError as error:
        return Routed("design_question", "the router did not answer", None, version, error)
    raw = str(found.get("intent", "")).strip().lower()
    intent: Intent = raw if raw in INTENTS else "design_question"  # type: ignore[assignment]
    return Routed(intent, str(found.get("reason", ""))[:200], turn, version)
