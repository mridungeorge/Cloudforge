"""JSON Schemas for the catalog's rule, profile, pattern, recipe, library and compliance files
(brief section 20: every one has a schema and is validated in CI). Each schema comes from the
Pydantic model that loads the file; recipes, which the pricing engine reads as plain data, get
a model here that describes them."""

from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from cloudforge.agent.patterns import Pattern
from cloudforge.catalog.services import Curated, NeedsFile
from cloudforge.library import Entry, Link
from cloudforge.priorities import Profile
from cloudforge.review.controls import ControlMap
from cloudforge.review.engine import RuleSpec
from cloudforge.suggest import AdviceFile


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RulesFile(_Model):
    rules: list[RuleSpec]


class LibraryFile(_Model):
    links: dict[str, Link]
    entries: list[Entry]


class RecipeSource(_Model):
    """Which part of a provider's price list to keep. {name} placeholders are filled from sizes."""

    keep: str
    service: str | None = None
    location: str | None = None
    operations: str | None = None
    attributes: dict[str, str] = Field(default_factory=dict)
    global_prefix: str | None = None
    offer: str | None = None
    savings_plan: bool = False  # Azure: keep the meter's savings plan rates


class ExactSource(_Model):
    """Google Cloud: a name for each price, and the exact SKU description it stands for."""

    id: str
    prices: dict[str, str | dict[Literal["on_demand", "reserved_1y", "reserved_3y"], str]]
    # One price for every region, though the API lists it under a few.
    worldwide: dict[str, str] = Field(default_factory=dict)


class RecipeLine(_Model):
    """One SKU query and one quantity formula (brief section 10)."""

    id: str
    label: str
    service: str
    usage: str | None = None
    operation: str | None = None
    attributes: dict[str, str] | str | None = None
    source: str | None = None
    quantity: str = "0"
    commit: Literal["reserved", "savings_plan"] | None = None
    when: str | None = None
    when_kinds: list[str] = Field(default_factory=list)


class RecipeEdge(_Model):
    label: str
    service: str
    usage: str
    operation: str | None = None
    quantity: str = "gb"


class RecipesFile(_Model):
    assumptions: list[str]
    sources: dict[str, RecipeSource] | list[RecipeSource] | dict[str, ExactSource]
    places: dict[str, str] = Field(default_factory=dict)  # Google Cloud: region id to city
    platform: list[RecipeLine]
    shared: list[RecipeLine] = Field(default_factory=list)
    kinds: dict[str, list[RecipeLine]]
    savings_plans: list[str] = Field(default_factory=list)  # AWS services with plan rates
    edges: dict[str, RecipeEdge]
    unpriced: dict[str, str] = Field(default_factory=dict)  # kind: why a cost is missing


# name -> (catalog files it covers, schema builder)
FILE_SCHEMAS: dict[str, tuple[str, Callable[[], dict[str, Any]]]] = {
    "pattern": ("patterns/*.yaml", Pattern.model_json_schema),
    "profile": ("profiles/*.yaml", Profile.model_json_schema),
    "rules": ("rules/*.yaml", RulesFile.model_json_schema),
    "library": ("library/*.yaml", LibraryFile.model_json_schema),
    "recipes": ("recipes/*.yaml", RecipesFile.model_json_schema),
    "controls": ("compliance/*.yaml", ControlMap.model_json_schema),
    "advice": ("advice/*.yaml", AdviceFile.model_json_schema),
    "needs": ("services/needs.yaml", NeedsFile.model_json_schema),
    "curated": ("services/curated.yaml", Curated.model_json_schema),
}
