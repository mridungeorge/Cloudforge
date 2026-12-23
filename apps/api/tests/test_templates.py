"""A design can start from any reference pattern."""

import pytest
from cloudforge.agent.patterns import load_patterns
from cloudforge.catalog.loader import Catalog
from cloudforge.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_every_template_makes_a_valid_design(catalog: Catalog) -> None:
    listed = client.get("/v1/catalog/templates").json()
    assert [t["id"] for t in listed] == list(load_patterns(catalog.root))
    for template in listed:
        start = {"name": "t", "template": template["id"], "region": "uk_south"}
        made = client.post("/v1/projects", json=start | {"environment": "dev"})
        assert made.status_code == 201, made.text
        ir = made.json()["ir"]
        assert ir["nodes"] and ir["placement"]["primary_region"] == "uk_south"
        assert ir["project"]["environment"] == "dev"


@pytest.mark.parametrize("wrong", [{"template": "nope"}, {"region": "atlantis"}])
def test_an_unknown_start_is_refused(wrong: dict[str, str]) -> None:
    assert client.post("/v1/projects", json={"name": "t"} | wrong).status_code == 422


def test_a_template_fills_an_empty_design_once_per_version() -> None:
    made = client.post("/v1/projects", json={"name": "t"}).json()
    body = {"base_version": made["version"], "template": "serverless_api"}
    done = client.post(f"/v1/projects/{made['id']}/template", json=body)
    assert done.status_code == 200 and len(done.json()["ir"]["nodes"]) == 8
    assert client.post(f"/v1/projects/{made['id']}/template", json=body).status_code == 409
