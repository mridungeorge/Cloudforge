"""Google Cloud availability (brief section 11). Covers FR-09 and FR-10.

Composites are worked out by hand from the figures on Google's SLA pages read on 2026-12-05.
"""

from decimal import Decimal
from pathlib import Path

import pytest
from cloudforge.availability.engine import assess, load_sla
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR

TESTS = Path(__file__).parent
D = Decimal


def design(name: str) -> ArchitectureIR:
    return ArchitectureIR.model_validate_json(
        (TESTS / "golden" / f"{name}.json").read_text("utf-8")
    )


@pytest.mark.parametrize(
    ("name", "composite"),
    [
        # 100 DNS x 99.99 Armor x 99.95 CDN x 99.99 load balancer x 99.99 instances in
        # multiple zones x 99.9 Redis Standard tier (the bucket path is the same 99.9)
        ("three_tier", D("99.820")),
        # 99.99 Armor x 99.99 load balancer x 99.95 Cloud Run x 99.95 Pub/Sub x 99.95 Pub/Sub
        ("container_platform", D("99.830")),
    ],
)
def test_composite_matches_the_hand_calculation(
    catalog: Catalog, name: str, composite: Decimal
) -> None:
    result = assess(design(name), catalog, cloud="gcp")
    assert result.cloud == "gcp"
    assert result.composite_pct == composite


def test_the_database_path_uses_cloud_sql_with_high_availability(catalog: Catalog) -> None:
    result = assess(design("three_tier"), catalog, cloud="gcp")
    path = next(p for p in result.paths if p.nodes[-1] == "db")
    # 99.99 x 99.95 x 99.99 x 99.99 x 99.95 Cloud SQL Enterprise edition with HA
    assert path.composite_pct == D("99.870")
    db = next(c for c in path.components if c.node_id == "db")
    assert db.sla_key == "cloud_sql_ha"


def test_cdn_and_armor_count_as_hops(catalog: Catalog) -> None:
    # Both run on the load balancer's front ends but publish their own figures; counting them
    # can only lower the result, so the floor is never overstated.
    result = assess(design("three_tier"), catalog, cloud="gcp")
    kinds = {c.kind for path in result.paths for c in path.components}
    assert {"waf", "cdn", "load_balancer_http"} <= kinds


def test_api_gateway_has_no_published_figure(catalog: Catalog) -> None:
    result = assess(design("serverless_api"), catalog, cloud="gcp")
    assert result.composite_pct is None
    api = next(c for p in result.paths for c in p.components if c.node_id == "api")
    assert api.availability_pct is None
    assert "no SLA page" in api.configuration


@pytest.mark.parametrize(("node", "prop"), [("cache", "multi_zone"), ("db", "multi_zone")])
def test_a_zonal_database_or_basic_cache_has_no_figure(
    catalog: Catalog, node: str, prop: str
) -> None:
    ir = design("three_tier")
    next(n for n in ir.nodes if n.id == node).props[prop] = False
    result = assess(ir, catalog, cloud="gcp")
    assert result.composite_pct is None


def test_one_instance_uses_the_single_instance_figure(catalog: Catalog) -> None:
    ir = design("three_tier")
    next(n for n in ir.nodes if n.id == "web").props["min_instances"] = 1
    result = assess(ir, catalog, cloud="gcp")
    web = next(c for p in result.paths for c in p.components if c.node_id == "web")
    assert web.availability_pct == D("99.9")


def test_every_figure_cites_a_google_page(catalog: Catalog) -> None:
    sla = load_sla(catalog.root / "sla" / "gcp.yaml")
    for entry in sla["services"].values():
        assert entry["url"].startswith("https://cloud.google.com/")
        assert entry["url"].endswith("/sla")
    for key, entry in sla["recovery"].items():
        if key != "rto_floor_minutes":
            assert entry["url"].startswith("https://cloud.google.com/")


def test_recovery_uses_google_figures(catalog: Catalog) -> None:
    serverless = assess(design("serverless_api"), catalog, cloud="gcp")
    orders = next(r for r in serverless.recovery if r.node_id == "orders")
    assert orders.rpo_minutes == 1
    assert orders.source_url and "firestore" in orders.source_url
    # Cloud SQL states no recovery point objective, so point-in-time recovery is not counted
    # and the design's daily backup policy is the best it has.
    three_tier = assess(design("three_tier"), catalog, cloud="gcp")
    db = next(r for r in three_tier.recovery if r.node_id == "db")
    assert db.rpo_minutes == 1440
    assert db.mechanism == "daily backups"


def test_cloud_nat_is_not_reported_as_a_single_point(catalog: Catalog) -> None:
    # Cloud NAT is a regional managed service, not a gateway in one zone.
    result = assess(design("three_tier"), catalog, cloud="gcp")
    assert not any(p["node_id"] == "nat" for p in result.single_points_of_failure)


def site(cdn_drawn: bool) -> ArchitectureIR:
    nodes = [{"id": "site", "kind": "static_site", "name": "Site"}]
    edges = [
        {"from": "internet", "to": "site", "protocol": "https", "port": 443, "exposure": "public"}
    ]
    if cdn_drawn:
        nodes.append({"id": "cdn", "kind": "cdn", "name": "CDN"})
        edges = [
            {
                "from": "internet",
                "to": "cdn",
                "protocol": "https",
                "port": 443,
                "exposure": "public",
            },
            {"from": "cdn", "to": "site", "protocol": "https", "port": 443},
        ]
    return ArchitectureIR.model_validate(
        {
            "schema_version": "1.0",
            "project": {"name": "site", "environment": "prod", "owner": "team"},
            "requirements": {"workload_type": "web", "availability_target_pct": 99.85},
            "placement": {"primary_region": "au_east", "zones": 2},
            "nodes": nodes,
            "edges": edges,
        }
    )


@pytest.mark.parametrize(
    ("cloud", "composite"),
    [
        # 99.9 CloudFront, which the generator adds in front of the bucket, x 99.9 S3
        ("aws", D("99.800")),
        # 99.99 load balancer x 99.95 Cloud CDN (the site module's own) x 99.9 the bucket
        ("gcp", D("99.840")),
    ],
)
def test_a_static_site_counts_what_is_deployed_in_front_of_it(
    catalog: Catalog, cloud: str, composite: Decimal
) -> None:
    result = assess(site(cdn_drawn=False), catalog, cloud=cloud)
    assert result.composite_pct == composite
    assert result.meets_target is False  # 99.85 was reported as met before


def test_a_drawn_cdn_is_not_counted_twice(catalog: Catalog) -> None:
    (path,) = assess(site(cdn_drawn=True), catalog, cloud="aws").paths
    assert [c.kind for c in path.components] == ["cdn", "static_site"]
