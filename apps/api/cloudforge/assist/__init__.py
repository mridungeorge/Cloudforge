"""The fixed-workflow model tasks from brief section 17. Each calls one task through LLMClient."""

from typing import Any

from cloudforge.agent.context import load_prompt
from cloudforge.llm.client import Turn


def system(task: str) -> tuple[list[dict[str, Any]], str]:
    """The task's newest prompt as one cached system block, and its version."""
    prompt, version = load_prompt(task)
    return [{"type": "text", "text": prompt, "cache_control": {"type": "ephemeral"}}], version


def data(tag: str, body: str, **attributes: str) -> str:
    """Wrap untrusted text so it cannot close its own tag."""
    attrs = "".join(f' {k}="{v}"' for k, v in attributes.items())
    safe = body.replace(f"</{tag}", f"<\\/{tag}")
    return f"<{tag}{attrs}>\n{safe}\n</{tag}>"


def strict(properties: dict[str, Any]) -> dict[str, Any]:
    """A JSON schema object where every key is declared and required."""
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def call_row(task: str, turn: Turn, prompt_version: str, trace_id: str) -> dict[str, Any]:
    """One llm_calls row for a finished call."""
    return {
        "trace_id": trace_id,
        "task": task,
        "model": turn.model,
        "prompt_version": prompt_version,
        "input_tokens": turn.input_tokens,
        "output_tokens": turn.output_tokens,
        "cache_read_tokens": turn.cache_read_tokens,
        "cache_write_tokens": turn.cache_write_tokens,
        "cost_usd": str(turn.cost_usd),
        "first_token_ms": turn.first_token_ms,
        "total_ms": turn.total_ms,
        "stop_reason": turn.stop_reason,
        "used_fallback": turn.used_fallback,
        "retry_count": turn.retries,
    }
