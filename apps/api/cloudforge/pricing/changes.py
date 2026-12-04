"""What a price refresh changed, whether a person should be asked to approve it, and the
catalog version bump that goes with it (brief section 10, NFR-09)."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from cloudforge.catalog.loader import Catalog
from cloudforge.ir.models import ArchitectureIR
from cloudforge.pricing.engine import estimate
from cloudforge.pricing.models import PriceBook

# Propose even unchanged prices after this long: a price may be 8 days old at most (NFR-09) and
# the display-currency rate 5.
REFRESH_AFTER = timedelta(days=4)
CAREFUL_PERCENT = Decimal(20)
MAX_ROWS = 100

Tiers = list[tuple[Decimal, Decimal]]


@dataclass(frozen=True)
class Change:
    book: str
    sku: str
    price_type: str
    before: Tiers | None
    after: Tiers | None

    @property
    def percent(self) -> Decimal | None:
        """The change in the first paid tier, when there is one on both sides."""
        old = next((usd for _, usd in self.before or [] if usd), None)
        new = next((usd for _, usd in self.after or [] if usd), None)
        if old is None or new is None:
            return None
        return ((new - old) / old * 100).quantize(Decimal("0.1"))

    @property
    def careful(self) -> bool:
        """A price that vanished, or moved a lot, may be a broken match and not a new price."""
        if self.before is None:
            return False
        if self.after is None:
            return True
        percent = self.percent
        return percent is None or abs(percent) >= CAREFUL_PERCENT


@dataclass(frozen=True)
class Total:
    design: str
    cloud: str
    before: Decimal
    after: Decimal
    unpriced: int


def load_books(prices: Path) -> dict[str, PriceBook]:
    return {
        path.relative_to(prices).with_suffix("").as_posix(): PriceBook.model_validate_json(
            path.read_text("utf-8")
        )
        for path in sorted(prices.rglob("*.json"), key=lambda p: p.parts)
    }


def _tiers(book: PriceBook | None) -> dict[tuple[str, str], Tiers]:
    if book is None:
        return {}
    return {
        (f"{s.service} {s.usage} {s.operation} [{s.sku_id}]", s.price_type): [
            (t.start, t.usd) for t in s.tiers
        ]
        for s in book.skus
    }


def compare(before: dict[str, PriceBook], after: dict[str, PriceBook]) -> list[Change]:
    changes = []
    for name in sorted(before.keys() | after.keys()):
        old, new = _tiers(before.get(name)), _tiers(after.get(name))
        for key in sorted(old.keys() | new.keys()):
            if old.get(key) != new.get(key):
                changes.append(Change(name, key[0], key[1], old.get(key), new.get(key)))
    return changes


def is_needed(before: dict[str, PriceBook], changes: list[Change], now: datetime) -> bool:
    fetched = [s.fetched_at for book in before.values() for s in book.skus]
    return bool(changes) or not fetched or now - min(fetched) > REFRESH_AFTER


def sample_totals(
    catalog: Catalog,
    before: dict[str, PriceBook],
    after: dict[str, PriceBook],
    designs: list[Path],
) -> list[Total]:
    """What the reference designs cost with the old and the new prices."""
    rows = []
    for path in designs:
        ir = ArchitectureIR.model_validate_json(path.read_text("utf-8"))
        region = catalog.regions[ir.placement.primary_region]
        for cloud, name in (("aws", region.aws), ("azure", region.azure)):
            key = f"{cloud}/{name}"
            if key not in before or key not in after:
                continue
            old = estimate(ir, catalog, before[key], with_range=False)
            new = estimate(ir, catalog, after[key], with_range=False)
            rows.append(
                Total(
                    path.stem,
                    cloud,
                    old.totals.on_demand,
                    new.totals.on_demand,
                    len(new.unavailable),
                )  # fmt: skip
            )
    return rows


def _price(tiers: Tiers | None) -> str:
    if tiers is None:
        return "-"
    return ", ".join(f"{usd}" + (f" from {start}" if start else "") for start, usd in tiers)


def report(changes: list[Change], totals: list[Total]) -> str:
    """The pull request description. Careful rows come first."""
    careful = [c for c in changes if c.careful]
    lines = [f"{len(changes)} price(s) differ; {len(careful)} to check carefully. USD."]
    if totals:
        lines += ["", "| Reference design | Cloud | Before | After | Unpriced lines |",
                  "|---|---|---|---|---|"]  # fmt: skip
        lines += [f"| {t.design} | {t.cloud} | {t.before} | {t.after} | {t.unpriced} |"
                  for t in totals]  # fmt: skip
    for title, rows in (("Check carefully", careful),
                        ("Other changes", [c for c in changes if not c.careful])):  # fmt: skip
        if not rows:
            continue
        lines += ["", f"## {title}", "", "| Book | Price | Type | Before | After | Change |",
                  "|---|---|---|---|---|---|"]  # fmt: skip
        for c in rows[:MAX_ROWS]:
            move = "removed" if c.after is None else "new" if c.before is None else ""
            move = move or (f"{c.percent}%" if c.percent is not None else "tiers changed")
            sku = c.sku.replace("|", "/")
            lines.append(
                f"| {c.book} | {sku} | {c.price_type} | {_price(c.before)} | "
                f"{_price(c.after)} | {move} |"
            )
        if len(rows) > MAX_ROWS:
            lines.append(f"\n{len(rows) - MAX_ROWS} more rows are in the file diff.")
    return "\n".join(lines) + "\n"


def bump_version(catalog_root: Path, changed: int, now: datetime) -> str:
    """A price refresh is a catalog change: raise the patch number and say what happened."""
    path = catalog_root / "VERSION"
    major, minor, patch = (int(part) for part in path.read_text("utf-8").strip().split("."))
    version = f"{major}.{minor}.{patch + 1}"
    path.write_text(f"{version}\n", "utf-8", newline="\n")
    notes = catalog_root / "upgrades.yaml"
    entry = (
        f"- version: {version}\n"
        f"  notes: ['Prices refreshed on {now.date().isoformat()}; {changed} changed.']\n"
        "  action: Estimates may differ. Generated infrastructure is unchanged.\n"
    )
    notes.write_text(notes.read_text("utf-8").rstrip("\n") + "\n" + entry, "utf-8", newline="\n")
    return version
