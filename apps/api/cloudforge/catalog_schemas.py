"""JSON Schemas for the catalog files loaded through a Pydantic model, so an editor or CI can
check a file before the API loads it. Pricing recipes are read as plain data by the pricing
engine and have no schema (DECISIONS.md)."""

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict

from cloudforge.agent.patterns import Pattern
from cloudforge.library import Entry, Link
from cloudforge.priorities import Profile
from cloudforge.review.engine import RuleSpec


class RulesFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rules: list[RuleSpec]


class LibraryFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    links: dict[str, Link]
    entries: list[Entry]


# name -> (catalog files it covers, schema builder)
FILE_SCHEMAS: dict[str, tuple[str, Callable[[], dict[str, Any]]]] = {
    "pattern": ("patterns/*.yaml", Pattern.model_json_schema),
    "profile": ("profiles/*.yaml", Profile.model_json_schema),
    "rules": ("rules/*.yaml", RulesFile.model_json_schema),
    "library": ("library/*.yaml", LibraryFile.model_json_schema),
}
