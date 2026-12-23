"""Any provider service can be drawn; the engines say plainly what they do not know about it."""

import json
from pathlib import Path

import pytest
from cloudforge.catalog import services
from cloudforge.catalog.loader import Catalog
from cloudforge.generate.bundle import build
from cloudforge.generate.common import GenerationError
from cloudforge.ir.models import ArchitectureIR
from cloudforge.ir.validate import validate_graph
from cloudforge.main import app
from cloudforge.pricing.engine import estimate
from cloudforge.pricing.models import load_book
from fastapi.testclient import TestClient

from .conftest import ROOT

CLOUDS = ("aws", "azure", "gcp")
GOLDEN = Path(__file__).parent / "golden" / "three_tier.json"
STREAM = {"aws": "amazon-kinesis-data-streams", "azure": "event-hubs", "gcp": "pub-sub"}


def design(props: dict[str, str] | None = None) -> ArchitectureIR:
    """The three-tier design with its web tier writing to a stream CloudForge cannot build."""
    ir = json.loads(GOLDEN.read_text("utf-8"))
    ir["nodes"].append(
        {"id": "stream", "kind": "provider_service", "name": "Clickstream", "props": props or {}}
    )
    ir["edges"].append(
        {"from": "web", "to": "stream", "protocol": "https", "port": 443, "exposure": "private"}
    )
    return ArchitectureIR.model_validate(ir)


@pytest.mark.parametrize("cloud", CLOUDS)
def test_every_list_is_complete_and_from_the_provider(catalog: Catalog, cloud: str) -> None:
    listed = catalog.services[cloud]
    ids = [s.id for s in listed.services]
    assert len(ids) == len(set(ids)) > 150
    assert listed.source == services.SOURCES[cloud]
    host = ".".join(listed.source.split("/")[2].split(".")[-2:])  # Power BI is on www.microsoft.com
    assert all(s.name and s.category for s in listed.services)
    assert all(s.url.split("/")[2].endswith(host) for s in listed.services)


def test_supported_services_point_at_real_services_and_kinds(catalog: Catalog) -> None:
    supported = services.load_supported(catalog.root)
    for cloud in CLOUDS:
        ids = {s.id for s in catalog.services[cloud].services}
        assert set(supported[cloud]) <= ids
        assert set(supported[cloud].values()) <= set(catalog.kinds) - {"provider_service"}


def test_a_service_must_be_on_the_provider_list(catalog: Catalog) -> None:
    assert validate_graph(design(STREAM), catalog) == []
    assert validate_graph(design(), catalog) == []
    issues = validate_graph(design({"aws": "amazon-made-up"}), catalog)
    assert [i.code for i in issues] == ["unknown_service"]


@pytest.mark.parametrize("cloud", ["aws", "azure"])
def test_the_estimate_is_incomplete_and_never_guesses(catalog: Catalog, cloud: str) -> None:
    region = getattr(catalog.regions["au_east"], cloud)
    book = load_book(catalog.root, cloud, region)
    assert book is not None
    plain = estimate(ArchitectureIR.model_validate_json(GOLDEN.read_text("utf-8")), catalog, book)
    found = estimate(design(STREAM), catalog, book)
    line = next(x for x in found.lines if x.node_id == "stream")
    assert line.status == "price_unavailable" and line.on_demand is None
    assert "not priced by CloudForge yet" in line.label
    assert not found.complete
    assert found.totals == plain.totals


@pytest.mark.parametrize("cloud", CLOUDS)
def test_the_export_lists_what_it_leaves_out(catalog: Catalog, cloud: str) -> None:
    before = build(cloud, ArchitectureIR.model_validate_json(GOLDEN.read_text("utf-8")), catalog)
    after = build(cloud, design(STREAM), catalog)
    note = after["NOT_INCLUDED.md"]
    assert "NOT_INCLUDED.md" not in before
    assert catalog.service_name("provider_service", STREAM, cloud) in note
    assert "Connection: Web to Clickstream" in note
    same = [f for f in before if f.endswith((".tf", ".tfvars"))]
    assert same and all(after[f] == before[f] for f in same)


def test_a_design_of_only_provider_services_says_it_cannot_be_exported(catalog: Catalog) -> None:
    ir = design(STREAM)
    alone = ir.model_copy(update={"nodes": [ir.nodes[-1]], "edges": []})
    with pytest.raises(GenerationError, match="can export"):
        build("aws", alone, catalog)


def test_the_api_lists_every_service_and_its_supported_part(catalog: Catalog) -> None:
    body = TestClient(app).get("/v1/catalog/services").json()
    assert {c: len(body[c]) for c in CLOUDS} == {
        c: len([s for s in catalog.services[c].services if not s.hidden]) for c in CLOUDS
    }
    s3 = next(s for s in body["aws"] if s["id"] == "amazon-simple-storage-service")
    assert s3["kind"] == "object_storage"
    assert next(s for s in body["aws"] if s["id"] == "amazon-redshift")["kind"] is None


AWS_TOC = {
    "contents": [
        {"title": "Accessing AWS services", "href": "a.html"},
        {"title": "Analytics", "href": "analytics.html"},
        {"title": "Blockchain", "href": "blockchain.html"},
        {"title": "Next steps", "href": "n.html"},
    ]
}
PAGES = {
    "toc-contents.json": json.dumps(AWS_TOC),
    "analytics.html": '<h2 class="t">Analytics services</h2><h2 id="x">Amazon <b>Athena</b></h2>'
    '<h2 id="c">Compare AWS analytics services</h2>',
    "blockchain.html": "<h1>Blockchain</h1><dt>Amazon Managed Blockchain</dt>",
    "products": '<h2>Analytics</h2><h3>Azure Data Factory</h3><a href="https://h/products/df/">P</a>'
    "<h3>Not a product</h3><h2>Footer</h2>",
    "services": "<h3>Compute</h3><p><b>Batch</b>: jobs.</p><p><b>AI Solutions</b></p>"
    "<p><b>License Manager:</b> x</p><h3>Google Cloud Platform Premium Software</h3>"
    "<p><b>Sold software</b>: x</p>",
}


def test_parsing_keeps_services_and_drops_headings() -> None:
    def fetch(url: str) -> str:
        return PAGES[url.rsplit("/", 1)[1]]

    assert [s.name for s in services.aws_services(fetch)] == [
        "Amazon Athena",
        "Amazon Managed Blockchain",
    ]
    assert [(s.name, s.url) for s in services.azure_services(fetch)] == [
        ("Azure Data Factory", "https://h/products/df/")
    ]
    assert [s.name for s in services.gcp_services(fetch)] == ["Batch", "License Manager"]


def test_committed_lists_are_plain_utf8() -> None:
    for cloud in CLOUDS:
        path = ROOT / "packages" / "catalog" / "services" / f"{cloud}.json"
        assert b"\r" not in path.read_bytes()


def test_a_hidden_service_is_not_offered_but_still_opens(catalog: Catalog) -> None:
    body = TestClient(app).get("/v1/catalog/services").json()
    assert "savings-plans" not in {s["id"] for s in body["aws"]}
    assert validate_graph(design({"aws": "savings-plans"}), catalog) == []


@pytest.mark.parametrize(
    ("cloud", "typed", "service"),
    [
        ("aws", "ECR", "amazon-elastic-container-registry"),
        ("aws", "AWS Direct Connect", "direct-connect"),
        ("azure", "Azure AI Search", "foundry-iq"),
        ("azure", "Microsoft Entra ID", "microsoft-entra-id"),
        ("gcp", "Vertex AI", "gemini-platform-formerly-gemini-enterprise-agent-platform"),
        ("gcp", "Dataproc", "managed-service-for-apache-spark-formerly-dataproc"),
    ],
)
def test_the_names_people_type_find_the_service(
    catalog: Catalog, cloud: str, typed: str, service: str
) -> None:
    found = {s.id for s in catalog.services[cloud].services if typed in (s.name, *s.aliases)}
    assert service in found
    assert not any("(formerly" in s.name for s in catalog.services[cloud].services)


def test_event_grid_and_cloud_tasks_are_not_passed_off_as_other_services(catalog: Catalog) -> None:
    """The topic part builds Service Bus on Azure and the queue part builds Pub/Sub on Google."""
    supported = services.load_supported(catalog.root)
    assert supported["azure"]["event-grid"] == "event_bus"  # its own part, not a topic
    assert "cloud-tasks" not in supported["gcp"]


def test_almost_every_service_says_what_it_does(catalog: Catalog) -> None:
    for cloud in CLOUDS:
        shown = [s for s in catalog.services[cloud].services if not s.hidden]
        missing = [s.name for s in shown if not s.summary]
        assert len(missing) <= 15, (cloud, missing)


def test_every_need_names_real_services_and_is_met_on_two_clouds(catalog: Catalog) -> None:
    needs = services.load_needs(catalog.root)
    assert len({n.id for n in needs}) == len(needs) >= 30
    for need in needs:
        found = {"aws": need.aws, "azure": need.azure, "gcp": need.gcp}
        assert sum(bool(ids) for ids in found.values()) >= 2, need.id
        for cloud, ids in found.items():
            offered = {s.id for s in catalog.services[cloud].services if not s.hidden}
            assert set(ids) <= offered, (need.id, cloud, set(ids) - offered)
    assert len(TestClient(app).get("/v1/catalog/needs").json()) == len(needs)
