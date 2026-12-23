"""IR to Archify converters (brief section 14). Covers FR-15."""

import json
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from cloudforge.blueprint import archify
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

GOLDEN = Path(__file__).parent / "golden"
DESIGNS = sorted(p.stem for p in GOLDEN.glob("*.json"))
SCHEMAS = Path(__file__).parents[3] / "packages" / "catalog" / "archify" / "schemas"


def design(name: str) -> ArchitectureIR:
    return ArchitectureIR.model_validate_json((GOLDEN / f"{name}.json").read_text("utf-8"))


@cache
def validator(mode: str) -> Draft202012Validator:
    def load(name: str) -> Any:
        return json.loads((SCHEMAS / name).read_text("utf-8"))

    common = Resource.from_contents(load("common.schema.json"))
    registry = Registry().with_resources(
        [
            ("common.schema.json", common),
            ("https://github.com/tt-a1i/archify/schemas/common.schema.json", common),
        ]
    )
    return Draft202012Validator(load(f"{mode}.schema.json"), registry=registry)


def errors(mode: str, document: dict[str, Any]) -> list[str]:
    return [f"{list(e.absolute_path)}: {e.message}" for e in validator(mode).iter_errors(document)]


@pytest.mark.parametrize("name", DESIGNS)
@pytest.mark.parametrize("cloud", ["aws", "azure", "gcp"])
def test_every_diagram_matches_the_archify_schema(catalog: Catalog, name: str, cloud: str) -> None:
    diagrams = archify.diagrams(design(name), catalog, cloud)
    modes = [d.mode for d in diagrams]
    assert modes.count("architecture") == 1
    assert "sequence" in modes and "dataflow" in modes  # one of each per entry point
    for diagram in diagrams:
        assert not errors(diagram.mode, diagram.document), diagram.file
        assert diagram.document["meta"]["output"] == diagram.file.replace(".json", ".html")


def test_conversion_is_deterministic(catalog: Catalog) -> None:
    first = archify.diagrams(design("three_tier"), catalog, "aws")
    again = archify.diagrams(design("three_tier"), catalog, "aws")
    assert [d.document for d in first] == [d.document for d in again]


def test_architecture_shows_every_service_edge_and_boundary(catalog: Catalog) -> None:
    ir = design("three_tier")
    doc = archify.architecture(ir, catalog, "aws")
    ids = {c["id"] for c in doc["components"]}
    containers = {n.id for n in ir.nodes if n.kind in archify.CONTAINERS}
    assert ids == {n.id for n in ir.nodes} - containers | {"internet"}
    drawn = {(c["from"], c["to"]) for c in doc["connections"]}
    assert drawn == {(e.from_, e.to) for e in ir.edges}
    labels = [b["label"] for b in doc["boundaries"]]
    assert any(label.startswith("Region") for label in labels)
    services = {c["id"]: c["sublabel"] for c in doc["components"]}
    database = next(n for n in ir.nodes if n.kind == "sql_database")
    assert services[database.id] == catalog.kinds["sql_database"].clouds.aws.service


def test_sequence_follows_a_request_and_returns(catalog: Catalog) -> None:
    doc = archify.diagrams(design("three_tier"), catalog, "aws")
    sequence = next(d.document for d in doc if d.mode == "sequence")
    messages = sequence["messages"]
    assert messages[0]["from"] == "internet"
    assert messages[-1]["to"] == "internet" and messages[-1]["variant"] == "return"
    ys = [m["y"] for m in messages]
    assert ys == sorted(ys) and len(set(ys)) == len(ys)


def test_dataflow_stages_follow_the_path(catalog: Catalog) -> None:
    doc = archify.diagrams(design("serverless_api"), catalog, "aws")
    flow = next(d.document for d in doc if d.mode == "dataflow")
    stage = {n["id"]: n["stage"] for n in flow["nodes"]}
    assert stage["internet"] == 0
    for item in flow["flows"]:
        assert stage[item["to"]] >= stage[item["from"]] or item.get("variant") == "dashed"


def test_long_names_are_shortened_on_diagrams_and_stay_apart(catalog: Catalog) -> None:
    """A name wider than its box fails the diagram check, and with it the whole export."""
    raw = json.loads((GOLDEN / "three_tier.json").read_text("utf-8"))
    for node in raw["nodes"]:
        node["name"] = f"Customer records and orders database for the clinic, part {node['id']}"
    ir = ArchitectureIR.model_validate(raw)
    fits = {"architecture": 44, "sequence": 25, "dataflow": 17}
    for diagram in archify.diagrams(ir, catalog, "aws"):
        boxes = next(
            diagram.document[k]
            for k in ("components", "participants", "nodes")
            if k in diagram.document
        )
        labels = [b["label"] for b in boxes]
        assert all(len(label) <= fits[diagram.mode] for label in labels)
        assert len(labels) == len(set(labels))


def test_wide_characters_count_double() -> None:
    assert archify._short("a" * 17, 17) == "a" * 17
    assert archify._short("\u9867" * 17, 17) == "\u9867" * 8 + "\u2026"
