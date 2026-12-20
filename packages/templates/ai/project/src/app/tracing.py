"""Spans as JSON lines. Point ``sink`` at your tracing backend's exporter."""

import json
import sys
import time
from collections.abc import Callable
from typing import Any

Sink = Callable[[str], None]


class Tracer:
    def __init__(self, props: dict[str, Any] | None, sink: Sink | None = None) -> None:
        self.props = props
        self.sink = sink or (lambda line: print(line, file=sys.stderr))
        self.spans: list[dict[str, Any]] = []

    def record(self, node_id: str, event: str, body: str = "", **fields: Any) -> None:
        span: dict[str, Any] = {"at": time.time(), "node": node_id, "event": event} | fields
        if self.props is not None and self.props["store_prompt_bodies"]:
            span["body"] = body
        if self.props is not None and not self.props["cost_tracking"]:
            span.pop("usd", None)
        self.spans.append(span)
        if self.props is not None:  # a design without a tracing node records nothing outside
            self.sink(json.dumps(span))
