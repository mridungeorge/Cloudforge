"""The compliance control map (brief section 20): which published controls each review rule
helps with. It states what a check helps with; it never claims a design is compliant."""

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from cloudforge.catalog.loader import CatalogError

# The frameworks the brief names for the map.
FRAMEWORKS_REQUIRED = {
    "essential_eight",
    "ism",
    "privacy_act_au",
    "iso_27001",
    "soc_2",
    "pci_dss",
}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Framework(_Model):
    title: str
    publisher: str


class Control(_Model):
    framework: str
    control: str
    title: str


class ControlMap(_Model):
    frameworks: dict[str, Framework]
    rules: dict[str, list[Control]]


@lru_cache
def load_controls(root: Path) -> ControlMap:
    path = root / "compliance" / "controls.yaml"
    try:
        found = ControlMap.model_validate(yaml.safe_load(path.read_text("utf-8")))
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise CatalogError(f"{path.name}: {error}") from error
    unknown = {c.framework for tags in found.rules.values() for c in tags} - set(found.frameworks)
    if unknown:
        raise CatalogError(f"{path.name}: unknown frameworks {sorted(unknown)}")
    return found
