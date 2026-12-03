"""The API with a scripted model in place of Anthropic, for browser tests only."""

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "apps" / "api"), str(ROOT / "evals")]

import uvicorn  # noqa: E402
from cloudforge.agent.api import get_llm  # noqa: E402
from cloudforge.llm.client import LLMClient  # noqa: E402
from cloudforge.llm.config import load_config  # noqa: E402
from cloudforge.main import app  # noqa: E402
from scripted_model import FakeAnthropic, reply, text, tool_use  # noqa: E402


class Repeating(FakeAnthropic):
    """Every turn builds a static site, then says so."""

    def _stream(self, **request: Any) -> Any:
        if not self.replies:
            self.replies = [
                reply(tool_use("ir_apply_pattern", {"pattern_id": "static_site", "params": []})),
                reply(text("I added a static site behind a CDN.")),
            ]
        return super()._stream(**request)


# The intent router runs before each turn; answer it so the script holds only architect replies.
model = LLMClient(load_config(), Repeating(route="design_question"))
app.dependency_overrides[get_llm] = lambda: model
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]))
