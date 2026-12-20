"""Your tool implementations. Each tool in tools/<id>.json needs a function here.

A handler takes the validated arguments and returns text for the model. Until you write one, a
tool answers that it is not implemented, which keeps the wiring tests honest.
"""

from collections.abc import Callable
from typing import Any

Handler = Callable[[dict[str, Any]], str]

# TODO(owner): register a handler per tool id, for example HANDLERS["lookup"] = lookup_record.
HANDLERS: dict[str, Handler] = {}
