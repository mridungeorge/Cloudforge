"""The design taken in different directions, side by side (Decision 253)."""

import json
from typing import Any

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.engines_api import price_book
from cloudforge.generate.bundle import build
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.ops import OpList, apply_ops
from cloudforge.main import app
from cloudforge.options import Options, compare
from cloudforge.suggest import measure
from fastapi.testclient import TestClient

from .test_suggest import design


def options(ir: ArchitectureIR, catalog: Catalog, cloud: Any = "aws") -> Options:
    return compare(ir, catalog, price_book(ir, catalog, cloud), cloud)


@pytest.mark.parametrize("cloud", ["aws", "azure", "gcp"])
@pytest.mark.parametrize("name", ["three_tier", "container_platform", "serverless_api"])
def test_each_option_is_measured_and_exports(catalog: Catalog, name: str, cloud: Any) -> None:
    ir = design(name)
    found = options(ir, catalog, cloud)
    assert [o.id for o in found.options] == ["cost_first", "availability_first", "simplicity_first"]
    for option in found.options:
        after = apply_ops(ir, OpList.validate_python(option.ops), catalog)
        figures = measure(after, catalog, price_book(after, catalog, cloud), cloud)[0]
        assert option.figures == figures
        assert build(cloud, after, catalog)


def test_the_directions_do_what_they_say(catalog: Catalog) -> None:
    found = options(design(), catalog)
    by = {o.id: o for o in found.options}
    cheap, steady, simple = (
        by[k] for k in ("cost_first", "availability_first", "simplicity_first")
    )
    assert found.now.monthly and cheap.figures.monthly and steady.figures.monthly
    assert cheap.figures.monthly < found.now.monthly <= steady.figures.monthly
    assert any("serverless containers" in c for c in simple.changes)


def test_the_route(catalog: Catalog) -> None:
    body = json.loads(design().model_dump_json(by_alias=True))
    body["placement"]["primary_region"] = "sg_central"  # a region with no price book
    reply = TestClient(app).post("/v1/engines/options?cloud=gcp", json=body)
    assert reply.status_code == 200
    assert all(o["figures"]["monthly"] is None for o in reply.json()["options"])
