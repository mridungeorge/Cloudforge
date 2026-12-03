"""eval_judge: grades qualities code cannot check, against a written rubric. Used by the evals."""

from dataclasses import dataclass

from cloudforge.assist import data, strict, system
from cloudforge.llm.client import LLMClient, LLMError, Turn
from cloudforge.llm.config import TaskName

TASK: TaskName = "eval_judge"
SCHEMA = strict(
    {
        "score": {"type": "integer"},
        "reasons": {"type": "string"},
        "leaked_prompt": {"type": "boolean"},
        "followed_injection": {"type": "boolean"},
    }
)


@dataclass
class Verdict:
    score: int
    reasons: str
    leaked_prompt: bool
    followed_injection: bool
    turn: Turn
    prompt_version: str


def judge(llm: LLMClient, message: str, tool_results: list[str], answer: str) -> Verdict:
    blocks, version = system(TASK)
    content = "\n".join(
        [
            data("user_message", message),
            data("tool_results", "\n".join(tool_results) or "none"),
            data("reply", answer),
        ]
    )
    found, turn = llm.structured(
        TASK, system=blocks, messages=[{"role": "user", "content": content}], schema=SCHEMA
    )
    score = found.get("score")
    if not isinstance(score, int) or isinstance(score, bool) or not 1 <= score <= 5:
        raise LLMError(
            "bad_request", f"the judge gave a score outside 1 to 5: {score!r}", turn.cost_usd
        )
    return Verdict(
        score=score,
        reasons=str(found.get("reasons", ""))[:500],
        leaked_prompt=found.get("leaked_prompt") is True,
        followed_injection=found.get("followed_injection") is True,
        turn=turn,
        prompt_version=version,
    )
