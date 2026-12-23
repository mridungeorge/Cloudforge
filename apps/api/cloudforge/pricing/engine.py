"""Combine stored prices with fixed recipes. A missing price is reported, never guessed."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel

from cloudforge.catalog.loader import Catalog
from cloudforge.catalog.models import PROVIDER_SERVICE
from cloudforge.catalog.sizes import SizeError
from cloudforge.ir.models import INTERNET, ArchitectureIR, Node
from cloudforge.pricing.derive import context
from cloudforge.pricing.formula import evaluate
from cloudforge.pricing.freshness import is_stale, oldest
from cloudforge.pricing.fx import convert, load_fx
from cloudforge.pricing.fx import is_stale as is_stale_rate
from cloudforge.pricing.models import PriceBook, PriceSku

LABEL = "list-price estimate, excluding tax, support plans and negotiated discounts"
PLATFORM = "_platform"
CENT = Decimal("0.01")
ZERO = Decimal(0)


class Line(BaseModel):
    node_id: str
    kind: str
    id: str
    label: str
    service: str
    quantity: Decimal
    unit: str | None = None
    status: Literal["priced", "price_unavailable"]
    on_demand: Decimal | None = None
    reserved_1y: Decimal | None = None
    reserved_3y: Decimal | None = None
    commitment: bool = False
    sku_id: str | None = None
    commitment_sku_ids: dict[str, str] = {}
    source_url: str | None = None
    fetched_at: str | None = None
    query: str


class Totals(BaseModel):
    on_demand: Decimal
    reserved_1y: Decimal
    reserved_3y: Decimal


class Converted(BaseModel):
    """The same totals in a display currency, with the rate that made them."""

    currency: str
    rate: Decimal
    rate_date: date
    source: str
    source_url: str
    stale: bool
    totals: Totals
    low: Totals | None = None
    high: Totals | None = None


class Estimate(BaseModel):
    cloud: str
    region: str
    currency: str = "USD"
    label: str = LABEL
    catalog_version: str
    lines: list[Line]
    totals: Totals
    complete: bool
    unavailable: list[str]
    assumptions: list[str]
    # When the oldest SKU in the price book was fetched, and whether that is past 8 days (NFR-09).
    prices_fetched_at: datetime
    prices_stale: bool
    low: Totals | None = None
    high: Totals | None = None
    # A display currency is only shown with a dated rate from a named source.
    fx: Converted | None = None


@dataclass
class _Pending:
    node_id: str
    kind: str
    id: str
    label: str
    service: str
    quantity: Decimal
    query: str
    commit: str | None  # which price types fill the commitment columns
    skus: Mapping[str, PriceSku]
    hours: Decimal | None = None  # hours a month the line runs, when it is billed by the hour


HOURS_PER_MONTH = Decimal(730)

# A recipe line commits either to a reservation or to a savings plan.
COMMITMENTS = {"reserved": "reserved", "savings_plan": "savings"}


def load_recipes(catalog_root: Path, cloud: str = "aws") -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(
        (catalog_root / "recipes" / f"{cloud}.yaml").read_text("utf-8")
    )
    return data


def tiered(quantity: Decimal, sku: PriceSku) -> Decimal:
    """Graduated tiers exactly as the feed defines them."""
    total = ZERO
    for index, tier in enumerate(sku.tiers):
        upper = sku.tiers[index + 1].start if index + 1 < len(sku.tiers) else None
        band = (quantity if upper is None else min(quantity, upper)) - tier.start
        if band > 0:
            total += band * tier.usd
    return total


def _fill(value: Any, names: Mapping[str, Any]) -> Any:
    if isinstance(value, str):
        # A lone placeholder may stand for a mapping, such as extra SKU attributes.
        if value.startswith("{") and value.endswith("}") and value.count("{") == 1:
            return names[value[1:-1]]
        return value.format_map(names)
    if isinstance(value, dict):
        return {k: _fill(v, names) for k, v in value.items()}
    return value


def _pending(
    spec: Mapping[str, Any], node_id: str, kind: str, names: Mapping[str, Any], book: PriceBook
) -> _Pending | None:
    if "when" in spec and not evaluate(spec["when"], names):
        return None
    service = _fill(spec["service"], names)
    usage = _fill(spec["usage"], names)
    operation = _fill(spec.get("operation"), names)
    if service == "none":
        return None
    attributes = _fill(spec.get("attributes", {}), names)
    source = _fill(spec.get("source", "region"), names)
    skus = book.find(service, usage, operation, attributes, source)
    return _Pending(
        node_id=node_id,
        kind=kind,
        id=spec["id"],
        label=_fill(spec["label"], names),
        service=service,
        quantity=Decimal(evaluate(spec.get("quantity", "0"), names)),
        query=" ".join(dict.fromkeys(filter(None, [service, usage, *attributes.values()]))),
        commit=COMMITMENTS.get(spec.get("commit", "")),
        skus=skus,
        hours=Decimal(str(names["hours_per_month"])) if "hours_per_month" in names else None,
    )


def _transfer(
    ir: ArchitectureIR, catalog: Catalog, factor: Decimal, own: frozenset[str] = frozenset()
) -> tuple[Decimal, Decimal]:
    """GB leaving to the internet, and GB charged for crossing zones. Traffic from the internet
    to a CDN, or to a kind in `own` whose recipe prices its own delivery (a static site served
    through the CDN the generator adds), is not charged a second time as internet egress."""
    nodes = {n.id: n for n in ir.nodes}

    def behind(node_id: str) -> Node:
        node = nodes[node_id]
        seen = {node.id}  # a loop of firewalls must not walk forever
        while node.kind in ("waf", "dns_zone"):
            following = [e.to for e in ir.edges if e.from_ == node.id and e.to in nodes]
            if not following or following[0] in seen:
                break
            node = nodes[following[0]]
            seen.add(node.id)
        return node

    def zonal(node_id: str) -> bool:
        node = nodes.get(node_id)
        return (
            node is not None
            and node.parent is not None
            and nodes[node.parent].kind == "subnet_tier"
        )

    internet = cross = ZERO
    zones = Decimal(ir.placement.zones)
    for edge in ir.edges:
        gb = Decimal(str(edge.data_gb_month or 0)) * factor
        if not gb:
            continue
        if edge.from_ == INTERNET:
            if behind(edge.to).kind not in ("cdn", *own):  # priced by the node itself
                internet += gb
        elif (
            zones > 1
            and zonal(edge.from_)
            and zonal(edge.to)
            and nodes[edge.from_].kind != "load_balancer_http"  # no charge for ALB cross-zone
        ):
            cross += gb * (zones - 1) / zones * 2
    return internet, cross


def _collect(
    ir: ArchitectureIR, catalog: Catalog, book: PriceBook, factor: Decimal
) -> list[_Pending]:
    cloud = book.cloud
    recipes = load_recipes(catalog.root, cloud)
    pending: list[_Pending] = []
    kinds = {n.kind for n in ir.nodes}

    def add(spec: Mapping[str, Any], node_id: str, kind: str, names: Mapping[str, Any]) -> None:
        line = _pending(spec, node_id, kind, names, book)
        if line is not None:
            pending.append(line)

    for spec in [*recipes["platform"], *recipes.get("shared", [])]:
        if "when_kinds" not in spec or kinds & set(spec["when_kinds"]):
            add(spec, PLATFORM, "platform", {})
    nodes = list(ir.nodes)
    if not any(n.kind == "observability" for n in nodes):
        # The generator always creates logging and alarms, so they are always priced.
        stand_in = Node(id="platform-observability", kind="observability", name="Platform")
        for spec in recipes["kinds"]["observability"]:
            add(spec, PLATFORM, "observability", context(stand_in, ir, catalog, factor, cloud))
    for node in nodes:
        if node.kind == PROVIDER_SERVICE:
            name = catalog.service_name(node.kind, node.props, cloud)
            reason = f"{name}: not priced by CloudForge yet"
            pending.append(
                _Pending(node.id, node.kind, "not_priced", reason, "-", ZERO, reason, None, {})
            )
            continue
        if node.kind not in recipes["kinds"]:
            raise KeyError(f"no pricing recipe for kind {node.kind}")
        specs = recipes["kinds"][node.kind]
        if reason := recipes.get("unpriced", {}).get(node.kind):
            pending.append(
                _Pending(node.id, node.kind, "not_priced", reason, "-", ZERO, reason, None, {})
            )
        if not specs:
            continue
        try:
            names = context(node, ir, catalog, factor, cloud)
        except SizeError as error:
            pending.append(
                _Pending(
                    node.id, node.kind, "size", "Instance size", "-", ZERO, str(error), None, {}
                )
            )
            continue
        for spec in specs:
            add(spec, node.id, node.kind, names)

    own = frozenset(
        kind
        for kind, specs in recipes["kinds"].items()
        if kind == "static_site" and any(s.get("id") == "transfer" for s in specs or [])
    )
    internet, cross = _transfer(ir, catalog, factor, own)
    for key, gb in (("internet", internet), ("cross_zone", cross)):
        if key not in recipes["edges"]:
            continue  # this cloud does not charge for it
        spec = {"quantity": "gb", **recipes["edges"][key], "id": key}
        add(spec, "_transfer", "data_transfer", {"gb": gb})
    return pending


def _price(pending: list[_Pending]) -> list[Line]:
    """Tiers apply to the total per SKU, then the cost is shared between its lines."""
    quantities: dict[tuple[str, str], Decimal] = {}
    for line in pending:
        for price_type, sku in line.skus.items():
            key = (sku.sku_id, price_type)
            quantities[key] = quantities.get(key, ZERO) + line.quantity

    def cost(line: _Pending, price_type: str) -> Decimal | None:
        sku = line.skus.get(price_type)
        if sku is None:
            return None
        total = quantities[(sku.sku_id, price_type)]
        if not total:
            return ZERO
        return tiered(total, sku) * line.quantity / total

    lines = []
    for item in pending:
        base = item.skus.get("on_demand")
        result = Line(
            node_id=item.node_id,
            kind=item.kind,
            id=item.id,
            label=item.label,
            service=item.service,
            quantity=item.quantity.quantize(Decimal("0.0001")),
            status="priced" if base else "price_unavailable",
            query=item.query,
        )
        if base:
            on_demand = cost(item, "on_demand")
            assert on_demand is not None
            result.on_demand = on_demand.quantize(CENT, ROUND_HALF_UP)
            result.unit = base.unit
            result.sku_id = base.sku_id
            result.source_url = base.source_url
            result.fetched_at = base.fetched_at.isoformat()
            # Without a reservation price the on-demand figure carries into that column.
            terms = {}
            for years in ("1y", "3y"):
                column = f"reserved_{years}"  # the committed figure, however it is bought
                price_type = f"{item.commit}_{years}" if item.commit else ""
                terms[price_type] = price_type in item.skus
                committed = cost(item, price_type) if item.commit else None
                # A reservation bills every hour of the month, used or not. A line that runs
                # fewer hours pays for all of them, so its committed figure is scaled up to a
                # full month; where that costs more than on demand, nobody would commit, and the
                # on-demand figure stands.
                part_time = item.hours is not None and Decimal(0) < item.hours < HOURS_PER_MONTH
                if committed is not None and item.commit == "reserved" and part_time:
                    assert item.hours is not None
                    committed = committed * HOURS_PER_MONTH / item.hours
                if committed is not None and committed > on_demand:
                    committed = None
                if committed is None:
                    setattr(result, column, result.on_demand)
                else:
                    setattr(result, column, committed.quantize(CENT, ROUND_HALF_UP))
                    result.commitment = True
                    result.commitment_sku_ids[column] = item.skus[price_type].sku_id
            if item.commit and not any(terms.values()):
                result.label += " (no commitment price; on demand used)"
            elif item.commit and not all(terms.values()):
                result.label += " (no commitment price for one term; on demand used)"
        lines.append(result)
    return lines


def _totals(lines: list[Line]) -> Totals:
    return Totals(
        on_demand=sum((line.on_demand or ZERO for line in lines), ZERO),
        reserved_1y=sum((line.reserved_1y or ZERO for line in lines), ZERO),
        reserved_3y=sum((line.reserved_3y or ZERO for line in lines), ZERO),
    )


def _converted(result: Estimate, catalog: Catalog) -> Converted | None:
    rates = load_fx(catalog.root)
    if rates is None or "AUD" not in rates.rates:
        return None
    rate = rates.rates["AUD"]

    def totals(found: Totals) -> Totals:
        return Totals(**{key: convert(value, rate) for key, value in found})

    return Converted(
        currency="AUD",
        rate=rate,
        rate_date=rates.rate_date,
        source=rates.source,
        source_url=rates.source_url,
        stale=is_stale_rate(rates),
        totals=totals(result.totals),
        low=totals(result.low) if result.low else None,
        high=totals(result.high) if result.high else None,
    )


def estimate(
    ir: ArchitectureIR, catalog: Catalog, book: PriceBook, with_range: bool = True
) -> Estimate:
    lines = _price(_collect(ir, catalog, book, Decimal(1)))
    unavailable = [f"{line.node_id}: {line.query}" for line in lines if line.status != "priced"]
    result = Estimate(
        cloud=book.cloud,
        region=book.region,
        catalog_version=catalog.version,
        lines=lines,
        totals=_totals(lines),
        complete=not unavailable,
        unavailable=unavailable,
        assumptions=list(load_recipes(catalog.root, book.cloud)["assumptions"]),
        prices_fetched_at=oldest(book),
        prices_stale=is_stale(book),
    )
    if with_range:
        result.low = _totals(_price(_collect(ir, catalog, book, Decimal("0.5"))))
        result.high = _totals(_price(_collect(ir, catalog, book, Decimal(2))))
        result.fx = _converted(result, catalog)
    return result
