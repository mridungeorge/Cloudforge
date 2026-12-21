"""Runs a request through the design: entry, input checks, workflow or agent loop, retrieval,
model, tools with approval, output checks.

Every limit (steps, spend, timeout, tokens of context) is read from the design's node props.
An agent loop called as a tool shares its caller's spend and time, so nesting cannot raise them.
"""

import json
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app import guardrails
from app.client import ModelClient, ModelError, Reply, make_client
from app.design import Design, Node
from app.handlers import HANDLERS
from app.retrieval import Index, Retriever
from app.tracing import Tracer

Approve = Callable[[str, dict[str, Any]], bool]
ORCHESTRATORS = ("workflow", "agent_loop")
NO_LIMIT = 1000  # a design that sets max_steps to 0 still stops somewhere
DAY_S = 86_400


def deny(tool_id: str, arguments: dict[str, Any]) -> bool:
    """The default approver refuses, so nothing acts until you connect a real approval step."""
    return False


@dataclass(frozen=True)
class Caller:
    """Who is asking. Memory and access-filtered retrieval are kept apart by these ids; a caller
    with no id gets no session or user memory and no access-filtered passages."""

    user: str = ""
    session: str = ""


ANYONE = Caller()


@dataclass
class Result:
    text: str
    blocked: str | None = None
    sources: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    steps: int = 0
    tools_run: list[str] = field(default_factory=list)
    tools_refused: list[str] = field(default_factory=list)
    usd: float = 0.0
    stopped: str | None = None


class Runtime:
    def __init__(
        self,
        design: Design | None = None,
        client: ModelClient | None = None,
        approve: Approve = deny,
        tracer: Tracer | None = None,
    ) -> None:
        self.design = design or Design()
        self.client = client or make_client(self.design.lens)
        self.approve = approve
        tracing = self.design.of("tracing")
        self.tracer = tracer or Tracer(tracing[0].props if tracing else None)
        self.indexes = {n.id: Index() for n in self.design.of("vector_index", "keyword_index")}
        # (store id, session or user id) -> (time saved, text)
        self.memory: dict[tuple[str, str], list[tuple[float, str]]] = {}

    # -- entry

    def run(self, entry_id: str, text: str, caller: Caller = ANYONE) -> Result:
        return self.walk(self.design.nodes[entry_id], text, Result(""), caller)

    def walk(self, node: Node, text: str, result: Result, caller: Caller = ANYONE) -> Result:
        self.tracer.record(node.id, "enter", text)
        if node.kind == "input_guardrail":
            checked = guardrails.check_input(guardrails.load(self.design.root, node.id), text)
            result.notes += checked.notes
            if checked.blocked:
                result.blocked = checked.blocked
                result.text = f"I can't help with that: {checked.blocked}."
                self.tracer.record(node.id, "blocked", reason=checked.blocked)
                return result
            text = checked.text
        if node.kind in ORCHESTRATORS:
            return self.orchestrate(node, text, result, caller)
        if node.kind == "chat_model":
            result.text = self.call_model(
                node, "", [{"role": "user", "content": text}], [], result
            ).text
            return result
        following = self.design.callees(
            node.id, "input_guardrail", *ORCHESTRATORS, "ai_gateway", "chat_model"
        )
        if not following:
            result.stopped = f"{node.id} calls nothing that can answer"
            return result
        return self.walk(following[0], text, result, caller)

    # -- workflow and agent loop

    def models_of(self, node: Node) -> list[Node]:
        direct = self.design.callees(node.id, "chat_model")
        for gateway in self.design.callees(node.id, "ai_gateway"):
            direct += self.design.callees(gateway.id, "chat_model")
        return direct

    def tools_of(self, node: Node) -> dict[str, Node]:
        tools = {t.id: t for t in self.design.callees(node.id, "tool")}
        tools |= {f"ask_{a.id}": a for a in self.design.callees(node.id, "agent_loop")}
        return tools

    def tool_definition(self, name: str, node: Node) -> dict[str, Any]:
        if node.kind == "agent_loop":
            return {
                "name": name,
                "description": f"Hand a task to {node.name} and get its answer back.",
                "strict": True,
                "input_schema": {
                    "type": "object",
                    "properties": {"task": {"type": "string"}},
                    "required": ["task"],
                    "additionalProperties": False,
                },
            }
        path = self.design.root / "tools" / f"{node.id}.json"
        definition: dict[str, Any] = json.loads(path.read_text("utf-8"))
        return definition

    def history(self, store: Node, caller: Caller) -> list[tuple[float, str]] | None:
        """The store's history for this caller, by the store's scope, without expired entries.
        None when the scope needs an id the caller does not have."""
        scope = store.props.get("scope", "session")
        who = "" if scope == "shared" else caller.user if scope == "user" else caller.session
        if scope != "shared" and not who:
            return None
        kept = time.time() - float(store.props.get("retention_days", 30)) * DAY_S
        entries = self.memory.setdefault((store.id, who), [])
        entries[:] = [entry for entry in entries if entry[0] >= kept]
        return entries

    def orchestrate(
        self,
        node: Node,
        text: str,
        result: Result,
        caller: Caller = ANYONE,
        deadline: float = math.inf,
        spend_cap: float = math.inf,
    ) -> Result:
        """``deadline`` and ``spend_cap`` are what a calling loop has left; this loop's own limits
        can only lower them."""
        models = self.models_of(node)
        if not models:
            result.stopped = f"{node.id} has no model to call"
            return result
        model = models[0]
        context: list[str] = []
        retrieved = False
        for retriever in self.design.callees(node.id, "retriever"):
            retrieved = True
            found = Retriever(self.design, retriever, self.indexes).search(text, caller.user)
            for passage in found:
                cited = retriever.props["citations"]
                context.append(f"[{passage.source}] {passage.text}" if cited else passage.text)
                if cited and passage.source not in result.sources:
                    result.sources.append(passage.source)
        stores = self.design.callees(node.id, "memory_store")
        for store in stores:
            budget = int(store.props["history_tokens"])
            history = " ".join(entry for _, entry in self.history(store, caller) or []).split()
            context.insert(0, "Earlier: " + " ".join(history[-budget:])) if history else None
        system = (self.design.root / "prompts" / f"{model.id}.md").read_text("utf-8")
        if context:
            system += "\n\n<context>\n" + "\n".join(context) + "\n</context>"
        tools = self.tools_of(node)
        definitions = [self.tool_definition(name, tool) for name, tool in tools.items()]
        messages: list[dict[str, Any]] = [{"role": "user", "content": text}]
        limit = int(node.props["max_steps"]) or NO_LIMIT
        spend_cap = min(spend_cap, float(node.props.get("max_spend_usd_per_run", 0)) or math.inf)
        deadline = min(deadline, time.monotonic() + float(node.props.get("timeout_s", 3600)))
        reply = Reply("")
        started = result.usd

        def over() -> str | None:
            if result.usd - started >= spend_cap:
                return f"{node.id} reached its spend limit"
            if time.monotonic() >= deadline:
                return f"{node.id} ran out of time"
            return None

        while True:
            result.steps += 1
            try:
                reply = self.call_model(model, system, messages, definitions, result)
            except ModelError as error:
                result.stopped = str(error)
                break
            if not reply.tool_calls:
                break
            if result.steps >= limit:
                result.stopped = f"{node.id} reached its limit of {limit} steps"
                break
            messages.append({"role": "assistant", "content": reply.content})
            answers = []
            for call in reply.tool_calls:  # limits are checked before every call, not per reply
                result.stopped = over()
                if result.stopped:
                    break
                left = spend_cap - (result.usd - started)
                tool = tools.get(call.name)
                content = self.run_tool(tool, call.name, call.input, result, caller, deadline, left)
                answers.append({"type": "tool_result", "tool_use_id": call.id, "content": content})
            if result.stopped:
                break
            messages.append({"role": "user", "content": answers})
        result.text = reply.text
        for guard in self.design.callees(node.id, "output_guardrail"):
            rules = guardrails.load(self.design.root, guard.id)
            checked = guardrails.check_output(rules, result.text, result.sources, retrieved)
            result.notes += checked.notes
            if checked.blocked:
                result.blocked = checked.blocked
                result.text = "I can't share that reply."
                break
            result.text = checked.text
        if result.blocked is None:  # remember only what passed the output checks
            for store in stores:
                entries = self.history(store, caller)
                if entries is not None:
                    entries += [(time.time(), text), (time.time(), result.text)]
        return result

    # -- model and tools

    def call_model(
        self,
        node: Node,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        result: Result,
    ) -> Reply:
        settings = self.design.models[node.id]
        try:
            reply = self.client.complete(node, settings, system, messages, tools)
        except ModelError as error:
            backup = self.design.fallback_of(node.id)
            self.tracer.record(node.id, "model_error", reason=str(error))
            if backup is None:
                raise
            return self.call_model(backup, system, messages, tools, result)
        usd = 0.0
        if settings.input_usd is not None and settings.output_usd is not None:
            usd = (
                reply.input_tokens * settings.input_usd + reply.output_tokens * settings.output_usd
            ) / 1_000_000
        result.usd += usd
        self.tracer.record(
            node.id,
            "model",
            reply.text,
            input_tokens=reply.input_tokens,
            output_tokens=reply.output_tokens,
            usd=usd,
        )
        return reply

    def run_tool(
        self,
        tool: Node | None,
        name: str,
        arguments: dict[str, Any],
        result: Result,
        caller: Caller = ANYONE,
        deadline: float = math.inf,
        spend_left: float = math.inf,
    ) -> str:
        if tool is None:
            return f"there is no tool named {name}"
        if tool.kind == "agent_loop":
            task = str(arguments.get("task", ""))
            inner = self.orchestrate(tool, task, Result(""), caller, deadline, spend_left)
            result.usd += inner.usd
            result.tools_run += inner.tools_run
            result.tools_refused += inner.tools_refused
            return inner.text or inner.stopped or ""
        needs_approval = bool(self.design.callees(tool.id, "human_approval"))
        if needs_approval and not self.approve(tool.id, arguments):
            result.tools_refused.append(tool.id)
            self.tracer.record(tool.id, "refused")
            return "A person did not approve this action. Do not retry it; tell the user."
        result.tools_run.append(tool.id)
        self.tracer.record(tool.id, "tool", json.dumps(arguments))
        handler = HANDLERS.get(tool.id)
        if handler is None:
            return f"{tool.id} is not implemented yet"
        return handler(arguments)
