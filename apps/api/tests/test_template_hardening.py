"""Secure defaults in the exported Terraform modules (security audit fixes)."""

import json
from pathlib import Path

import pytest
from cloudforge.catalog.loader import Catalog
from cloudforge.generate.aws import generate as generate_aws
from cloudforge.generate.azure import generate as generate_azure
from cloudforge.ir.models import ArchitectureIR

GOLDEN = Path(__file__).parent / "golden"


@pytest.fixture(scope="module")
def three_tier() -> ArchitectureIR:
    return ArchitectureIR.model_validate(json.loads((GOLDEN / "three_tier.json").read_text()))


def block(text: str, header: str) -> str:
    """The body of the first top-level block that starts with ``header``."""
    start = text.index(header)
    end = text.index("\n}\n", start)
    return text[start:end]


def test_a_cdn_caches_a_dynamic_origin_only_when_the_origin_says_so(
    three_tier: ArchitectureIR, catalog: Catalog
) -> None:
    edge = generate_aws(three_tier, catalog)["infra/modules/edge/main.tf"]
    policy = block(edge, 'resource "aws_cloudfront_cache_policy" "this"')
    assert 'default_ttl = each.value.origin_type == "site" ? each.value.cache_seconds : 0' in policy


def test_the_platform_key_serves_aws_services_for_this_account_only(
    three_tier: ArchitectureIR, catalog: Catalog
) -> None:
    security = generate_aws(three_tier, catalog)["infra/modules/security/main.tf"]
    services = security[security.index('sid       = "AwsServices"') :]
    services = services[: services.index("statement {")]
    assert 'variable = "aws:SourceAccount"' in services
    assert "values   = [local.account]" in services


def test_single_vms_keep_instance_credentials_from_containers(catalog: Catalog) -> None:
    compute = (catalog.root / "templates/aws/modules/compute/main.tf").read_text("utf-8")
    instance = block(compute, 'resource "aws_instance" "this"')
    assert "http_put_response_hop_limit = 1" in instance


def test_front_door_does_not_cache_the_dynamic_app(
    three_tier: ArchitectureIR, catalog: Catalog
) -> None:
    edge = generate_azure(three_tier, catalog)["infra/modules/edge/main.tf"]
    route = block(edge, 'resource "azurerm_cdn_frontdoor_route" "this"')
    assert "cache {" not in route


def test_eks_nodes_keep_pods_away_from_the_node_role(catalog: Catalog) -> None:
    """Security audit X-139a856fa4: IMDSv2 with a hop limit of 1 on the node group."""
    compute = Path(__file__).parents[3] / "packages/catalog/templates/aws/modules/compute/main.tf"
    text = compute.read_text("utf-8")
    group = block(text, 'resource "aws_eks_node_group" "this"')
    assert "aws_launch_template.eks_node[each.key].id" in group
    template = block(text, 'resource "aws_launch_template" "eks_node"')
    assert 'http_tokens                 = "required"' in template
    assert "http_put_response_hop_limit = 1" in template
