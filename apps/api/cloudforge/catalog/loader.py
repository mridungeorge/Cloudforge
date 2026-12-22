"""Load catalog YAML and build a typed Pydantic model per kind for props and usage."""

import ipaddress
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, create_model, model_validator

from cloudforge.catalog import services
from cloudforge.catalog.models import (
    NEUTRAL_KINDS,
    PROVIDER_SERVICE,
    FieldSpec,
    KindEntry,
    Region,
    RegionsFile,
)


class CatalogError(Exception):
    """A catalog file is wrong. The message names the file."""


@dataclass(frozen=True)
class Catalog:
    root: Path
    version: str
    kinds: Mapping[str, KindEntry]
    regions: Mapping[str, Region]
    props_models: Mapping[str, type[BaseModel]]
    usage_models: Mapping[str, type[BaseModel]]
    services: Mapping[str, services.ServiceList]
    """Every service each cloud offers, from the provider's own list."""

    def service_name(self, kind: str, props: Mapping[str, Any], cloud: str) -> str:
        """The provider's name for one component, on one cloud."""
        if kind != PROVIDER_SERVICE:
            return str(getattr(self.kinds[kind].clouds, cloud).service)
        chosen = props.get(cloud)
        for service in self.services[cloud].services:
            if service.id == chosen:
                return service.name
        return "No service chosen for this cloud"

    def resolve_props(self, kind: str, given: Mapping[str, Any]) -> dict[str, Any]:
        """Apply defaults and check bounds. Raises pydantic.ValidationError."""
        return self.props_models[kind].model_validate(dict(given)).model_dump()

    def resolve_usage(self, kind: str, given: Mapping[str, Any]) -> dict[str, Any]:
        return self.usage_models[kind].model_validate(dict(given)).model_dump()


def _cidr(value: str) -> str:
    if "/" not in value:
        raise ValueError("expected CIDR notation such as 10.0.0.0/16")
    ipaddress.IPv4Network(value)
    return value


def _annotation(spec: FieldSpec) -> Any:
    if spec.enum is not None:
        return Literal[tuple(spec.enum)]
    if spec.type == "cidr":
        return Annotated[str, AfterValidator(_cidr)]
    if spec.pattern is not None:
        return Annotated[str, Field(pattern=f"^(?:{spec.pattern})$")]
    base: type = {"integer": int, "number": float, "string": str, "boolean": bool}[spec.type]
    if spec.min is None and spec.max is None:
        return base
    cast = int if spec.type == "integer" else float
    return Annotated[
        base,
        Field(
            ge=None if spec.min is None else cast(spec.min),
            le=None if spec.max is None else cast(spec.max),
        ),
    ]


def _field_model(
    name: str, specs: Mapping[str, FieldSpec], ordered: list[list[str]]
) -> type[BaseModel]:
    def check_order(self: BaseModel) -> BaseModel:
        for low, high in ordered:
            if getattr(self, low) > getattr(self, high):
                raise ValueError(f"{low} must not exceed {high}")
        return self

    fields: dict[str, Any] = {key: (_annotation(spec), spec.default) for key, spec in specs.items()}
    validators: dict[str, Any] = {"check_order": model_validator(mode="after")(check_order)}
    return create_model(
        name,
        __config__=ConfigDict(extra="forbid", strict=True, allow_inf_nan=False),
        __validators__=validators,
        **fields,
    )


def _read_yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise CatalogError(f"{path.name}: {error}") from error


def _load_kind(path: Path) -> tuple[KindEntry, type[BaseModel], type[BaseModel]]:
    try:
        entry = KindEntry.model_validate(_read_yaml(path))
        if entry.kind != path.stem:
            raise ValueError(f"file name does not match kind '{entry.kind}'")
        unknown = {entry.kind, *entry.allowed_parents, *entry.connects_to} - NEUTRAL_KINDS
        if unknown:
            raise ValueError(f"not one of the neutral kinds: {sorted(unknown)}")
        for pair in entry.ordered:
            if len(pair) != 2 or not set(pair) <= entry.props.keys():
                raise ValueError(f"ordered must name two props: {pair}")
        props = _field_model(f"{entry.kind}_props", entry.props, entry.ordered)
        usage = _field_model(f"{entry.kind}_usage", entry.usage, [])
        for model, specs in ((props, entry.props), (usage, entry.usage)):
            try:
                model.model_validate({key: spec.default for key, spec in specs.items()})
            except ValueError as error:
                raise ValueError(f"default breaks its own limits: {error}") from error
    except ValueError as error:
        raise CatalogError(f"{path.name}: {error}") from error
    return entry, props, usage


def load_catalog(root: Path) -> Catalog:
    try:
        version = (root / "VERSION").read_text(encoding="utf-8").strip()
        regions = RegionsFile.model_validate(_read_yaml(root / "regions.yaml")).regions
        lists = services.load_lists(root)
    except (OSError, ValueError) as error:
        raise CatalogError(f"{root}: {error}") from error

    loaded = [
        _load_kind(path) for path in sorted((root / "kinds").glob("*.yaml"), key=lambda p: p.parts)
    ]
    if not loaded:
        raise CatalogError(f"{root}: no kinds found")
    return Catalog(
        root=root,
        version=version,
        kinds={entry.kind: entry for entry, _, _ in loaded},
        regions=regions,
        props_models={entry.kind: props for entry, props, _ in loaded},
        usage_models={entry.kind: usage for entry, _, usage in loaded},
        services=lists,
    )
