"""The AWS size ladder checked against the price feed (brief section 20). FR-08, NFR-07."""

import re

import pytest
import yaml
from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.sizes import SizeError, instance_size, offered, rds_usage_size
from cloudforge.ir.models import Node
from cloudforge.pricing.models import load_book
from cloudforge.pricing.sync_aws import load_rules


def node() -> Node:
    return Node.model_validate(
        {"id": "db", "kind": "sql_database", "name": "Database", "props": {}}
    )


def test_rds_names_larger_classes_as_the_feed_does() -> None:
    assert rds_usage_size("db.m7g.large") == "db.m7g.large"
    assert rds_usage_size("db.m7g.xlarge") == "db.m7g.xl"
    assert rds_usage_size("db.r7g.2xlarge") == "db.r7g.2xl"


def test_sync_rule_keeps_every_database_size(catalog: Catalog) -> None:
    keep = load_rules(catalog.root)["AmazonRDS"]["keep"]
    sizes = yaml.safe_load((catalog.root / "sizes" / "aws.yaml").read_text("utf-8"))
    for entry in sizes["database"]:
        usage = f"InstanceUsage:{rds_usage_size(entry['type'])}"
        assert re.fullmatch(keep, usage), usage


@pytest.mark.parametrize("region", ["ap-southeast-2", "ap-southeast-4"])
def test_every_size_picked_in_a_region_has_a_price_there(catalog: Catalog, region: str) -> None:
    book = load_book(catalog.root, "aws", region)
    assert book is not None
    usages = {s.usage for s in book.skus if s.price_type == "on_demand"}
    for vcpu, memory in [(2, 4), (2, 16), (4, 32), (8, 64), (16, 64)]:
        size = instance_size(catalog.root, node(), "database", vcpu, memory, region=region)
        assert f"InstanceUsage:{rds_usage_size(size)}" in usages, (region, size)


def test_melbourne_skips_sizes_its_feed_does_not_sell(catalog: Catalog) -> None:
    # Melbourne's feed has no db.r7g classes; Sydney's has them.
    assert not offered(catalog.root, "database", "db.r7g.large", "aws", "ap-southeast-4")
    assert offered(catalog.root, "database", "db.r7g.large", "aws", "ap-southeast-2")
    sydney = instance_size(catalog.root, node(), "database", 2, 16, region="ap-southeast-2")
    melbourne = instance_size(catalog.root, node(), "database", 2, 16, region="ap-southeast-4")
    assert sydney == "db.r7g.large"
    assert melbourne != sydney


def test_no_size_names_the_region(catalog: Catalog) -> None:
    with pytest.raises(SizeError, match="in ap-southeast-4"):
        instance_size(catalog.root, node(), "database", 64, 1024, region="ap-southeast-4")


def test_without_a_region_the_ladder_is_unchanged(catalog: Catalog) -> None:
    assert instance_size(catalog.root, node(), "database", 2, 16) == "db.r7g.large"
