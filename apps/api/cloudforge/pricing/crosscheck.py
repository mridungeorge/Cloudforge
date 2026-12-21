"""Cross-check the engine's prices against Infracost (brief sections 10 and 12, step 11; NFR-07).

Infracost reads the generated Terraform, with a usage file built here from the same usage values
the engine used, and prices it from its Cloud Pricing API. Generated resources are keyed by IR
node id, so each node's Infracost total can be set against the engine's own. A gap above 10% on
a compared node fails the check.

A node is compared when both sides price it and its kind's usage maps onto Infracost's usage
keys (COMPARED below); the rest are listed as not compared, with the reason. Infracost needs a
network connection and an API key, so it runs in its own container, not in the offline sandbox,
and only when INFRACOST_API_KEY is set.
"""

import json
import os
import re
import subprocess
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from cloudforge.catalog.loader import Catalog
from cloudforge.generate.pipeline import StepResult, write_files
from cloudforge.ir.models import ArchitectureIR
from cloudforge.pricing.engine import Estimate

IMAGE = "infracost/infracost:ci-0.10"
GAP = Decimal("0.10")
MILLION = 1_000_000
_KEY = re.compile(r'\["([^"]+)"\]')

# Infracost usage keys per resource type, as functions of the node's resolved usage. Resource
# addresses are module.<module>.<type>.<name>["<node id>"] in every generated bundle.
USAGE: dict[str, dict[str, tuple[str, Any]]] = {
    "aws": {
        "function": ("compute.aws_lambda_function.this", lambda u: {
            "monthly_requests": int(u["invocations_million_month"] * MILLION),
            "request_duration_ms": int(u["avg_duration_ms"]),
        }),
        "object_storage": ("data.aws_s3_bucket.this", lambda u: {
            "standard": {
                "storage_gb": u["storage_gb"],
                # The engine assumes half writes, half reads.
                "monthly_tier_1_requests": int(u["requests_million_month"] * MILLION / 2),
                "monthly_tier_2_requests": int(u["requests_million_month"] * MILLION / 2),
            },
        }),
        "api_gateway": ("edge.aws_apigatewayv2_api.this", lambda u: {
            "monthly_requests": int(u["requests_million_month"] * MILLION),
        }),
        "queue": ("data.aws_sqs_queue.this", lambda u: {
            "monthly_requests": int(u["requests_million_month"] * MILLION),
        }),
        "pubsub_topic": ("data.aws_sns_topic.this", lambda u: {
            "monthly_requests": int(u["messages_million_month"] * MILLION),
        }),
        "nosql_database": ("data.aws_dynamodb_table.this", lambda u: {
            "storage_gb": u["storage_gb"],
            "monthly_read_request_units": int(u["reads_million_month"] * MILLION),
            "monthly_write_request_units": int(u["writes_million_month"] * MILLION),
        }),
        "cdn": ("edge.aws_cloudfront_distribution.this", lambda u: {
            "monthly_data_transfer_to_internet_gb": {"australia": u["data_gb_month"]},
            "monthly_https_requests": {"australia": int(u["requests_million_month"] * MILLION)},
        }),
        "waf": ("edge.aws_wafv2_web_acl.regional", lambda u: {
            "monthly_requests": int(u["requests_million_month"] * MILLION),
        }),
        "vm_group": ("compute.aws_autoscaling_group.this", lambda u: {
            "instances": u["avg_instances"],
        }),
        "kubernetes": ("compute.aws_eks_node_group.this", lambda u: {
            "instances": u["avg_nodes"],
        }),
    },
    "azure": {
        "object_storage": ("data.azurerm_storage_account.objects", lambda u: {
            "storage_gb": u["storage_gb"],
            "monthly_write_operations": int(u["requests_million_month"] * MILLION / 2),
            "monthly_read_operations": int(u["requests_million_month"] * MILLION / 2),
        }),
        "vm_group": ("compute.azurerm_linux_virtual_machine_scale_set.this", lambda u: {
            "instances": u["avg_instances"],
        }),
    },
}  # fmt: skip

# Kinds whose whole price Infracost can see from the Terraform and the usage file. Load
# balancers (capacity units), NAT (keyed by zone, not node), backups, logs and data transfer
# are priced from assumptions Infracost has no key for, so they are shown, not compared.
COMPARED = {
    "aws": {"function", "object_storage", "api_gateway", "queue", "pubsub_topic",
            "nosql_database", "cdn", "waf", "vm_group", "vm_single", "sql_database", "cache",
            "kubernetes", "container_service", "dns_zone", "secrets", "kms_key"},
    # Flex Consumption functions, Container Apps and Managed Redis are newer than Infracost's
    # Azure coverage, so they show as not priced rather than as gaps.
    "azure": {"object_storage", "vm_group", "vm_single", "sql_database"},
}  # fmt: skip


def usage_file(ir: ArchitectureIR, catalog: Catalog, cloud: str) -> str:
    """An Infracost usage file (version 0.1) from the usage values the engine prices."""
    found: dict[str, dict[str, Any]] = {}
    for node in ir.nodes:
        mapping = USAGE.get(cloud, {}).get(node.kind)
        if not mapping:
            continue
        address, build = mapping
        module, rest = address.split(".", 1)
        usage = catalog.resolve_usage(node.kind, node.usage)
        found[f'module.{module}.{rest}["{node.id}"]'] = build(usage)
    return yaml.safe_dump({"version": "0.1", "resource_usage": found}, sort_keys=True)


@dataclass
class Row:
    node_id: str
    kind: str
    engine: Decimal | None
    infracost: Decimal | None
    compared: bool
    reason: str = ""

    @property
    def gap(self) -> Decimal | None:
        if self.engine is None or self.infracost is None:
            return None
        larger = max(self.engine, self.infracost)
        return Decimal(0) if not larger else abs(self.engine - self.infracost) / larger


@dataclass
class CrossCheck:
    rows: list[Row] = field(default_factory=list)
    engine_total: Decimal = Decimal(0)
    infracost_total: Decimal = Decimal(0)

    @property
    def failures(self) -> list[Row]:
        return [r for r in self.rows if r.compared and r.gap is not None and r.gap > GAP]

    def report(self) -> str:
        lines = [
            "Cost cross-check against Infracost (list prices, USD a month, on demand).",
            f"Engine total {self.engine_total:.2f}, Infracost total {self.infracost_total:.2f}.",
            "",
        ]
        for r in sorted(self.rows, key=lambda r: r.node_id):
            engine = "-" if r.engine is None else f"{r.engine:.2f}"
            other = "-" if r.infracost is None else f"{r.infracost:.2f}"
            if r.compared and r.gap is not None:
                verdict = f"gap {r.gap * 100:.1f}%" + (" OVER 10%" if r.gap > GAP else "")
            else:
                verdict = f"not compared: {r.reason}"
            lines.append(
                f"{r.node_id:24} {r.kind:20} engine {engine:>10}  infracost {other:>10}  {verdict}"
            )
        return "\n".join(lines) + "\n"


def infracost_by_node(report: dict[str, Any]) -> dict[str, Decimal]:
    """Infracost's monthly cost per IR node, from `infracost breakdown --format json`."""
    costs: dict[str, Decimal] = defaultdict(Decimal)
    for project in report.get("projects") or []:
        for resource in (project.get("breakdown") or {}).get("resources") or []:
            match = _KEY.search(resource.get("name", ""))
            if match and resource.get("monthlyCost") is not None:
                costs[match.group(1)] += Decimal(str(resource["monthlyCost"]))
    return dict(costs)


def compare(ir: ArchitectureIR, cloud: str, engine: Estimate, report: dict[str, Any]) -> CrossCheck:
    theirs = infracost_by_node(report)
    ours: dict[str, Decimal] = defaultdict(Decimal)
    for line in engine.lines:
        if line.on_demand is not None:
            ours[line.node_id] += line.on_demand
    check = CrossCheck(
        engine_total=engine.totals.on_demand,
        infracost_total=Decimal(str(report.get("totalMonthlyCost") or 0)),
    )
    for node in ir.nodes:
        mine, other = ours.get(node.id), theirs.get(node.id)
        if mine is None and other is None:
            continue
        reason = ""
        if node.kind not in COMPARED.get(cloud, set()):
            reason = "priced from assumptions Infracost has no usage key for"
        elif mine is None:
            reason = "the engine does not price it"
        elif other is None:
            reason = "Infracost does not price it"
        check.rows.append(Row(node.id, node.kind, mine, other, not reason, reason))
    return check


def run_infracost(
    files: dict[str, str], usage: str, environment: str, api_key: str
) -> dict[str, Any]:
    """Infracost in its own container: the bundle read-only, network to the pricing API only."""
    with tempfile.TemporaryDirectory(prefix="cloudforge-cost-") as folder:
        work = Path(folder)
        write_files({k: v for k, v in files.items() if k.startswith("infra/")}, work)
        (work / "infracost-usage.yml").write_text(usage, encoding="utf-8")
        work.chmod(0o755)  # the temporary folder is 0700, and the sandbox user must read it
        done = subprocess.run(
            ["docker", "run", "--rm", "--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL",
             "--security-opt", "no-new-privileges", "--memory", "2g",
             "--pids-limit", "256", "--cpus", "2",
             "-e", "INFRACOST_API_KEY", "-e", "INFRACOST_SKIP_UPDATE_CHECK=true",
             "-e", "INFRACOST_NO_COLOR=true", "-v", f"{work}:/work:ro", IMAGE,
             "infracost", "breakdown", "--path", f"/work/infra/envs/{environment}",
             "--usage-file", "/work/infracost-usage.yml", "--format", "json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
            env=os.environ | {"INFRACOST_API_KEY": api_key}, check=False,
        )  # fmt: skip
    if done.returncode:
        raise RuntimeError(done.stderr.strip()[-2000:] or "infracost failed")
    result: dict[str, Any] = json.loads(done.stdout)
    return result


def crosscheck(
    files: dict[str, str], ir: ArchitectureIR, catalog: Catalog, cloud: str
) -> StepResult | None:
    """The pipeline step, or None when it cannot run: no key, or no price book for the cloud."""
    from cloudforge.engines_api import price_book
    from cloudforge.pricing.engine import estimate

    key = os.environ.get("INFRACOST_API_KEY")
    book = price_book(ir, catalog, cloud)  # type: ignore[arg-type]
    if not key or book is None or cloud not in COMPARED:
        return None
    engine = estimate(ir, catalog, book)
    try:
        report = run_infracost(files, usage_file(ir, catalog, cloud), ir.project.environment, key)
    except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
        return StepResult("cost-crosscheck", 1, f"Infracost could not run: {error}")
    check = compare(ir, cloud, engine, report)
    return StepResult("cost-crosscheck", 1 if check.failures else 0, check.report())
