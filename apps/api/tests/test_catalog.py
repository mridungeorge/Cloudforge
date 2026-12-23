"""Catalog loader (brief sections 6 and 20)."""

import json
import shutil
from pathlib import Path

import pytest
import yaml
from cloudforge.ai.schema import ai_file_schemas
from cloudforge.catalog.loader import Catalog, CatalogError, load_catalog
from cloudforge.catalog.models import (
    NEUTRAL_KINDS,
    PROVIDER_SERVICE,
    kind_json_schema,
    regions_json_schema,
)
from cloudforge.catalog_schemas import FILE_SCHEMAS
from cloudforge.generate.addons import KINDS as ADDON_KINDS
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from .conftest import ROOT

CATALOG_DIR = ROOT / "packages" / "catalog"


def test_all_26_kinds_and_the_provider_service(catalog: Catalog) -> None:
    assert set(catalog.kinds) == NEUTRAL_KINDS
    assert len(NEUTRAL_KINDS - {PROVIDER_SERVICE}) == 26 + len(ADDON_KINDS)
    assert catalog.version


def test_defaults_are_resolved(catalog: Catalog) -> None:
    props = catalog.resolve_props("vm_group", {"vcpu": 4})
    assert props["vcpu"] == 4
    assert props["min_instances"] == 2
    assert catalog.resolve_usage("vm_group", {})["hours_per_month"] == 730


def test_australian_regions_map_to_each_cloud(catalog: Catalog) -> None:
    east = catalog.regions["au_east"]
    assert (east.aws, east.azure, east.gcp) == (
        "ap-southeast-2",
        "australiaeast",
        "australia-southeast1",
    )


@pytest.mark.parametrize("name", ["kind", "regions"])
def test_files_match_committed_json_schema(name: str) -> None:
    schema = json.loads((CATALOG_DIR / "schema" / f"{name}.schema.json").read_text("utf-8"))
    current = kind_json_schema() if name == "kind" else regions_json_schema()
    assert schema == current, "run: python tasks.py schemas"
    files = (
        sorted((CATALOG_DIR / "kinds").glob("*.yaml"))
        if name == "kind"
        else [CATALOG_DIR / "regions.yaml"]
    )
    for path in files:
        Draft202012Validator(schema).validate(yaml.safe_load(path.read_text("utf-8")))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"kind": "mainframe"}, "mainframe"),
        ({"connects_to": ["mainframe"]}, "mainframe"),
        ({"usage": {"avg_instances": {"type": "number", "default": 0, "min": 1}}}, "default"),
        ({"extra_field": True}, "extra_field"),
    ],
)
def test_bad_entry_fails_loudly(tmp_path: Path, change: dict[str, object], message: str) -> None:
    broken = tmp_path / "catalog"
    shutil.copytree(CATALOG_DIR, broken)
    path = broken / "kinds" / "vm_group.yaml"
    entry = yaml.safe_load(path.read_text("utf-8")) | change
    path.write_text(yaml.safe_dump(entry), encoding="utf-8")
    with pytest.raises(CatalogError, match=message):
        load_catalog(broken)


@pytest.mark.parametrize("name", sorted(FILE_SCHEMAS))
def test_catalog_files_match_their_json_schema(name: str) -> None:
    pattern, make = FILE_SCHEMAS[name]
    schema = json.loads((CATALOG_DIR / "schema" / f"{name}.schema.json").read_text("utf-8"))
    assert schema == make(), "run: python tasks.py schemas"
    files = sorted(CATALOG_DIR.glob(pattern))
    assert files
    for path in files:
        Draft202012Validator(schema).validate(yaml.safe_load(path.read_text("utf-8")))


@pytest.mark.parametrize("name", sorted(ai_file_schemas()))
def test_ai_catalog_files_match_their_json_schema(name: str) -> None:
    pattern, make = ai_file_schemas()[name]
    root = CATALOG_DIR / "ai"
    schema = json.loads((root / "schema" / f"{name}.schema.json").read_text("utf-8"))
    assert schema == make(), "run: python tasks.py schemas"
    files = sorted(root.glob(pattern))
    assert files
    for path in files:
        Draft202012Validator(schema).validate(yaml.safe_load(path.read_text("utf-8")))


@pytest.mark.parametrize(
    "path", ["/health\" }\nx: {{ lookup('pipe','id') }}", "/a b", "{{ x }}", "health", "/x;y", ""]
)
def test_a_health_check_path_must_be_a_plain_url_path(catalog: Catalog, path: str) -> None:
    """The path goes into exported nginx and Ansible files (security audit F-e2e92a90b1)."""
    with pytest.raises(ValidationError):
        catalog.resolve_props("load_balancer_http", {"health_check_path": path})
    assert catalog.resolve_props(
        "load_balancer_http", {"health_check_path": "/healthz/ready-1.json"}
    )
