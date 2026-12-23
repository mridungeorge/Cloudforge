"""Conditions for the rules in packages/catalog/rules/review.yaml.

Each yields (node_id, detail, fix_ops). ``fix_ops`` are IR operations, or None when the fix
needs a human choice.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
from typing import Any

from cloudforge.availability.engine import Availability, request_paths
from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import INTERNET, ArchitectureIR, Node
from cloudforge.pricing.engine import Estimate

Hit = tuple[str | None, str, list[dict[str, Any]] | None]
Rule = Callable[["Facts"], Iterator[Hit]]
RULES: dict[str, Rule] = {}

STATEFUL = ("sql_database", "nosql_database", "object_storage", "vm_single")
COMPUTE = ("vm_group", "vm_single", "container_service", "kubernetes", "function")


@dataclass
class Facts:
    ir: ArchitectureIR
    catalog: Catalog
    availability: Availability
    cost: Estimate | None

    def of(self, *kinds: str) -> Iterator[tuple[Node, dict[str, Any]]]:
        for node in self.ir.nodes:
            if node.kind in kinds:
                yield node, self.catalog.resolve_props(node.kind, node.props)

    def kind(self, node_id: str) -> str:
        return next((n.kind for n in self.ir.nodes if n.id == node_id), node_id)

    def into(self, node_id: str) -> list[str]:
        return [self.kind(e.from_) for e in self.ir.edges if e.to == node_id]

    def out(self, node_id: str) -> list[str]:
        return [self.kind(e.to) for e in self.ir.edges if e.from_ == node_id]

    @property
    def target(self) -> float:
        return self.ir.requirements.availability_target_pct or 0.0

    @cached_property
    def on_path(self) -> set[str]:
        return {n for path in request_paths(self.ir) for n in path}


def rule(rule_id: str) -> Callable[[Rule], Rule]:
    def register(check: Rule) -> Rule:
        RULES[rule_id] = check
        return check

    return register


def update(node_id: str, **props: Any) -> list[dict[str, Any]]:
    return [{"op": "update_node", "id": node_id, "props": props}]


def placement(**patch: Any) -> list[dict[str, Any]]:
    return [{"op": "set_placement", "patch": patch}]


def _single_zone_data(f: Facts, kind: str) -> Iterator[Hit]:
    if f.target >= 99.9:
        for node, p in f.of(kind):
            if not p["multi_zone"]:
                yield node.id, f"{node.name} has multi_zone off", update(node.id, multi_zone=True)


@rule("AV01")
def db_single_zone(f: Facts) -> Iterator[Hit]:
    yield from _single_zone_data(f, "sql_database")


@rule("AV02")
def cache_single_zone(f: Facts) -> Iterator[Hit]:
    yield from _single_zone_data(f, "cache")


@rule("AV03")
def one_zone(f: Facts) -> Iterator[Hit]:
    if f.ir.placement.zones < 2 and f.target >= 99.9:
        yield None, "placement has one zone", placement(zones=2)


def _min_two(f: Facts, kind: str, low: str, high: str) -> Iterator[Hit]:
    for node, p in f.of(kind):
        if p[low] < 2:
            fix = update(node.id, **{low: 2, high: max(2, p[high])})
            yield node.id, f"{node.name} has {low} = {p[low]}", fix


@rule("AV04")
def vm_group_single(f: Facts) -> Iterator[Hit]:
    yield from _min_two(f, "vm_group", "min_instances", "max_instances")


@rule("AV05")
def container_single(f: Facts) -> Iterator[Hit]:
    yield from _min_two(f, "container_service", "min_instances", "max_instances")


@rule("AV06")
def cluster_single(f: Facts) -> Iterator[Hit]:
    yield from _min_two(f, "kubernetes", "min_nodes", "max_nodes")


@rule("AV07")
def single_vm(f: Facts) -> Iterator[Hit]:
    for node, _ in f.of("vm_single"):
        if node.id in f.on_path:
            yield node.id, f"{node.name} is one machine; use a virtual machine group", None


@rule("AV08")
def single_nat(f: Facts) -> Iterator[Hit]:
    # On Azure the generator makes one NAT gateway, and Google Cloud's Cloud NAT is a regional
    # service (Decision 208), so per_zone changes nothing on either.
    if f.availability.cloud in ("azure", "gcp"):
        return
    if f.ir.placement.zones > 1 and f.ir.project.environment == "prod":
        for node, p in f.of("nat_egress"):
            if not p["per_zone"]:
                yield (
                    node.id,
                    "a zone failure can cut outbound traffic",
                    update(node.id, per_zone=True),
                )


@rule("AV09")
def no_headroom(f: Facts) -> Iterator[Hit]:
    for kind, low, high in (
        ("vm_group", "min_instances", "max_instances"),
        ("container_service", "min_instances", "max_instances"),
        ("kubernetes", "min_nodes", "max_nodes"),
    ):
        for node, p in f.of(kind):
            if p[low] == p[high]:
                yield node.id, f"{low} equals {high}", update(node.id, **{high: p[low] * 2})


@rule("AV10")
def target_missed(f: Facts) -> Iterator[Hit]:
    a = f.availability
    if a.meets_target is False:
        change = a.cheapest_change
        detail = f"composite {a.composite_pct}% is below the target {a.target_pct}%"
        if change:
            detail += f"; {change.description} gives {change.composite_pct}%"
            if not change.meets_target:
                detail += " and no single change meets the target"
        if not change:
            detail += "; no redundancy change improves it, so revisit the target or the path"
        fix = change.ops if change and change.meets_target else None
        yield None, detail, fix


@rule("AV11")
def unknown_availability(f: Facts) -> Iterator[Hit]:
    for path in f.availability.paths:
        if path.composite_pct is None:
            yield path.weakest, "no published SLA on this path", None
            return


@rule("AV12")
def unbalanced(f: Facts) -> Iterator[Hit]:
    for node, p in f.of("vm_group", "container_service"):
        feeders = set(f.into(node.id))
        if p["min_instances"] > 1 and not feeders & {"load_balancer_http", "queue"}:
            yield node.id, f"nothing spreads work across {node.name}", None


@rule("AV13")
def two_zones_four_nines(f: Facts) -> Iterator[Hit]:
    if f.target >= 99.99 and f.ir.placement.zones == 2:
        yield None, "a third zone keeps redundancy during a zone failure", placement(zones=3)


@rule("RE01")
def no_backup(f: Facts) -> Iterator[Hit]:
    for node, _ in f.of(*STATEFUL):
        if "backup_policy" not in f.into(node.id):
            yield node.id, f"{node.name} is not a target of any backup policy", None


@rule("RE02")
def pitr_off(f: Facts) -> Iterator[Hit]:
    for node, p in f.of("sql_database", "nosql_database"):
        if not p["point_in_time_recovery"]:
            yield node.id, node.name, update(node.id, point_in_time_recovery=True)


@rule("RE03")
def short_db_retention(f: Facts) -> Iterator[Hit]:
    for node, p in f.of("sql_database"):
        if p["backup_retention_days"] < 7:
            yield node.id, node.name, update(node.id, backup_retention_days=7)


@rule("RE04")
def short_backup_retention(f: Facts) -> Iterator[Hit]:
    for node, p in f.of("backup_policy"):
        if p["retention_days"] < 30:
            yield node.id, node.name, update(node.id, retention_days=35)


@rule("RE05")
def rpo_missed(f: Facts) -> Iterator[Hit]:
    for check in f.availability.recovery:
        if check.rpo_met is False:
            best = f"{check.rpo_minutes} minutes" if check.rpo_minutes else "nothing"
            yield check.node_id, f"best recovery point is {best} ({check.mechanism})", None


@rule("RE06")
def rto_missed(f: Facts) -> Iterator[Hit]:
    if f.availability.rto_met is False:
        strategy = f.ir.placement.dr_strategy
        detail = f"{strategy} cannot restore within {f.ir.requirements.rto_minutes} minutes"
        yield None, detail, None


@rule("RE07")
def no_objectives(f: Facts) -> Iterator[Hit]:
    r = f.ir.requirements
    if (r.rpo_minutes is None or r.rto_minutes is None) and any(True for _ in f.of(*STATEFUL)):
        yield None, "set rpo_minutes and rto_minutes", None


@rule("RE08")
def dr_without_region(f: Facts) -> Iterator[Hit]:
    p = f.ir.placement
    if p.dr_strategy != "backup_restore" and not p.dr_region:
        yield None, p.dr_strategy, None


@rule("RE09")
def dr_same_region(f: Facts) -> Iterator[Hit]:
    if f.ir.placement.dr_region == f.ir.placement.primary_region:
        yield None, f.ir.placement.primary_region, None


@rule("RE10")
def unread_queue(f: Facts) -> Iterator[Hit]:
    for node, _ in f.of("queue"):
        if not set(f.out(node.id)) & set(COMPUTE):
            yield node.id, f"{node.name} has no consumer in the diagram", None


@rule("RE11")
def versioning_off(f: Facts) -> Iterator[Hit]:
    for node, p in f.of("object_storage"):
        if not p["versioning"]:
            yield node.id, node.name, update(node.id, versioning=True)


@rule("RE12")
def empty_backup(f: Facts) -> Iterator[Hit]:
    for node, _ in f.of("backup_policy"):
        if not f.out(node.id):
            yield node.id, f"connect {node.name} to the data it protects", None


@rule("RE13")
def visibility_too_short(f: Facts) -> Iterator[Hit]:
    functions: dict[str, tuple[Node, dict[str, Any]]] | None = None
    for node, p in f.of("queue"):
        for edge in f.ir.edges:
            if edge.from_ != node.id:
                continue
            if functions is None:  # resolved once per design, not once per edge
                functions = {fn.id: (fn, fp) for fn, fp in f.of("function")}
            if edge.to not in functions:
                continue
            fn, fp = functions[edge.to]
            needed = fp["timeout_seconds"] * 6
            if p["visibility_timeout_seconds"] < needed:
                fix = update(node.id, visibility_timeout_seconds=needed)
                yield node.id, f"needs at least {needed} seconds for {fn.name}", fix


@rule("RE14")
def topic_without_queue(f: Facts) -> Iterator[Hit]:
    for node, _ in f.of("pubsub_topic"):
        if set(f.out(node.id)) & set(COMPUTE):
            yield node.id, "a queue keeps messages while the worker is down", None


@rule("CO01")
def plaintext_entry(f: Facts) -> Iterator[Hit]:
    for edge in f.ir.edges:
        if edge.from_ == INTERNET and edge.protocol == "http":
            yield edge.to, "internet traffic uses http", None


@rule("CO02")
def plaintext_internal(f: Facts) -> Iterator[Hit]:
    for edge in f.ir.edges:
        if edge.from_ != INTERNET and edge.protocol == "http":
            yield edge.to, f"{edge.from_} -> {edge.to} uses http", None


@rule("CO03")
def no_waf(f: Facts) -> Iterator[Hit]:
    nodes = {n.id: n for n in f.ir.nodes}
    for edge in f.ir.edges:
        if edge.from_ != INTERNET or nodes[edge.to].kind in ("waf", "dns_zone", "static_site"):
            continue
        if "waf" not in f.into(edge.to):
            yield edge.to, f"add a WAF in front of {nodes[edge.to].name}", None


@rule("CO04")
def no_dedicated_key(f: Facts) -> Iterator[Hit]:
    sensitive = f.ir.requirements.data_classification in ("confidential", "restricted")
    if sensitive and not any(True for _ in f.of("kms_key")) and any(True for _ in f.of(*STATEFUL)):
        yield None, "data is encrypted with the shared platform key", None


@rule("CO05")
def public_placement(f: Facts) -> Iterator[Hit]:
    tiers = {n.id: p["tier"] for n, p in f.of("subnet_tier")}
    for node, _ in f.of("vm_group", "vm_single", "container_service", "kubernetes",
                        "sql_database", "cache"):  # fmt: skip
        if node.parent and tiers.get(node.parent) == "public":
            yield node.id, f"move {node.name} to a private or data subnet", None


@rule("CO06")
def restricted_at_edge(f: Facts) -> Iterator[Hit]:
    r = f.ir.requirements
    if r.data_classification == "restricted":
        for node, _ in f.of("cdn", "static_site"):
            residency = f" despite residency '{r.data_residency}'" if r.data_residency else ""
            yield node.id, f"edge locations may cache data outside the region{residency}", None


@rule("CO07")
def no_egress(f: Facts) -> Iterator[Hit]:
    has_compute = any(n.parent for n, _ in f.of("vm_group", "vm_single", "container_service",
                                                  "kubernetes"))  # fmt: skip
    if has_compute and not any(True for _ in f.of("nat_egress")):
        yield None, "add NAT egress in a public subnet so hosts can fetch updates", None


@rule("ID01")
def open_api(f: Facts) -> Iterator[Hit]:
    for node, p in f.of("api_gateway"):
        if not p["require_auth"]:
            yield node.id, node.name, update(node.id, require_auth=True)


@rule("ID02")
def app_must_authenticate(f: Facts) -> Iterator[Hit]:
    for node, _ in f.of("load_balancer_http"):
        if set(f.into(node.id)) & {INTERNET, "waf", "cdn", "dns_zone"}:
            yield node.id, "the load balancer does not authenticate requests", None


@rule("ID03")
def idle_identity(f: Facts) -> Iterator[Hit]:
    for node, _ in f.of("workload_identity"):
        if not f.out(node.id):
            yield node.id, f"{node.name} has no connections", None


@rule("ID04")
def pods_without_identity(f: Facts) -> Iterator[Hit]:
    for node, _ in f.of("kubernetes"):
        if f.out(node.id):
            yield node.id, "configure pod identity before pods call other services", None


@rule("CS01")
def over_budget(f: Facts) -> Iterator[Hit]:
    budget = f.ir.requirements.budget_monthly_usd
    if budget is not None and f.cost and f.cost.totals.on_demand > budget:
        yield (
            None,
            f"on demand USD {f.cost.totals.on_demand} against a budget of USD {budget}",
            None,
        )


@rule("CS02")
def no_budget(f: Facts) -> Iterator[Hit]:
    if f.ir.requirements.budget_monthly_usd is None:
        yield None, "set budget_monthly_usd to get budget checks and alarms", None


@rule("CS03")
def incomplete_estimate(f: Facts) -> Iterator[Hit]:
    if f.cost and not f.cost.complete:
        yield None, "; ".join(f.cost.unavailable[:3]), None


@rule("CS04")
def commitment_saving(f: Facts) -> Iterator[Hit]:
    if f.cost and f.cost.totals.on_demand:
        saving = f.cost.totals.on_demand - f.cost.totals.reserved_1y
        if saving / f.cost.totals.on_demand > Decimal("0.10"):
            yield None, f"about USD {saving} a month if usage stays steady for a year", None


@rule("CS05")
def nat_outside_prod(f: Facts) -> Iterator[Hit]:
    if f.availability.cloud == "azure":
        return
    if f.ir.project.environment != "prod" and f.ir.placement.zones > 1:
        for node, p in f.of("nat_egress"):
            if p["per_zone"]:
                yield node.id, "one gateway is enough here", update(node.id, per_zone=False)


@rule("CS06")
def multi_zone_outside_prod(f: Facts) -> Iterator[Hit]:
    if f.ir.project.environment != "prod" and f.target < 99.9:
        for node, p in f.of("sql_database"):
            if p["multi_zone"]:
                yield node.id, node.name, update(node.id, multi_zone=False)


@rule("CS07")
def old_versions(f: Facts) -> Iterator[Hit]:
    for node, p in f.of("object_storage"):
        if p["versioning"] and p["noncurrent_expiry_days"] > 365:
            yield node.id, node.name, update(node.id, noncurrent_expiry_days=365)


@rule("OP01")
def no_observability(f: Facts) -> Iterator[Hit]:
    if f.ir.nodes and not any(True for _ in f.of("observability")):
        fix = [{"op": "add_node", "kind": "observability", "name": "Monitoring"}]
        yield None, "add one to set the alert address and log retention", fix


@rule("OP02")
def placeholder_alerts(f: Facts) -> Iterator[Hit]:
    for node, p in f.of("observability"):
        if p["alert_email"].endswith("@example.com"):
            yield node.id, f"set a real alert_email on {node.name}", None


@rule("OP03")
def throttle_below_peak(f: Facts) -> Iterator[Hit]:
    peak = f.ir.requirements.requests_per_second_peak
    if peak:
        for node, p in f.of("api_gateway"):
            if p["throttle_rps"] < peak:
                fix = update(node.id, throttle_rps=peak, throttle_burst=peak * 2)
                yield node.id, f"throttle {p['throttle_rps']} rps, peak {peak} rps", fix


@rule("OP04")
def root_health_check(f: Facts) -> Iterator[Hit]:
    for node, p in f.of("load_balancer_http"):
        if p["health_check_path"] == "/":
            yield node.id, "a dedicated health path tells you more", None


@rule("OP05")
def solo_kubernetes(f: Facts) -> Iterator[Hit]:
    if f.ir.requirements.team_ops_maturity == "solo":
        for node, _ in f.of("kubernetes"):
            yield node.id, "a container service needs far less upkeep", None


@rule("OP06")
def solo_vms(f: Facts) -> Iterator[Hit]:
    if f.ir.requirements.team_ops_maturity == "solo":
        for node, _ in f.of("vm_group", "vm_single"):
            yield node.id, "a container service or functions need less patching", None


@rule("OP07")
def no_decisions(f: Facts) -> Iterator[Hit]:
    if f.ir.nodes and not f.ir.decisions:
        yield None, "record why the main choices were made", None
