"""Compare the self-design's Google Cloud estimate with a month of the real bill (portfolio task 8).

The bill comes from the Cloud Billing export to BigQuery, which the owner turns on in the console
(it holds data only from the day it is turned on). One month, in USD, by service:

    SELECT service.description AS service,
           ROUND(SUM(cost / currency_conversion_rate), 2) AS cost,
           ROUND(SUM((SELECT IFNULL(SUM(c.amount), 0) FROM UNNEST(credits) c)
                     / currency_conversion_rate), 2) AS credits
    FROM `PROJECT.DATASET.gcp_billing_export_v1_*`
    WHERE invoice.month = '202601' AND project.id = 'YOUR-PROJECT'
    GROUP BY service ORDER BY cost DESC

Save the result as CSV, then, from the repository root:

    PYTHONPATH=apps/api python -m cloudforge.bill bill.csv

`cost` is before credits, the number the trial's credit hides. The estimate is for the design in
docs/architecture, which has a load balancer, Cloud Armor and Cloud NAT that the trial does not run;
those show as "in the design, not billed" rather than as an error.
"""

import csv
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

CENT = Decimal("0.01")


@dataclass(frozen=True)
class Row:
    service: str
    estimate: Decimal | None
    billed: Decimal | None

    @property
    def difference_pct(self) -> Decimal | None:
        if self.estimate is None or self.billed is None or self.estimate == 0:
            return None
        return ((self.billed - self.estimate) / self.estimate * 100).quantize(Decimal("0.1"))


def read_bill(path: Path) -> dict[str, Decimal]:
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        if not reader.fieldnames or not {"service", "cost"} <= set(reader.fieldnames):
            raise ValueError(f"{path}: needs the columns service and cost (USD, before credits)")
        bill: dict[str, Decimal] = {}
        for line in reader:
            bill[line["service"]] = bill.get(line["service"], Decimal(0)) + Decimal(line["cost"])
        return bill


def compare(estimate: dict[str, Decimal], bill: dict[str, Decimal]) -> list[Row]:
    services = sorted(estimate.keys() | bill.keys())
    return [Row(s, estimate.get(s), bill.get(s)) for s in services]


def markdown(rows: list[Row]) -> str:
    def money(value: Decimal | None) -> str:
        return "-" if value is None else str(value.quantize(CENT))

    out = ["| Service | Estimate USD | Billed USD | Difference |", "|---|---|---|---|"]
    for row in rows:
        if row.billed is None:
            note = "in the design, not billed"
        elif row.estimate is None:
            note = "billed, not in the estimate"
        else:
            note = f"{row.difference_pct}%" if row.difference_pct is not None else "-"
        out.append(f"| {row.service} | {money(row.estimate)} | {money(row.billed)} | {note} |")
    total_e = sum((r.estimate for r in rows if r.estimate is not None), Decimal(0))
    total_b = sum((r.billed for r in rows if r.billed is not None), Decimal(0))
    out.append(f"| **Total** | {money(total_e)} | {money(total_b)} | |")
    return "\n".join(out) + "\n"


def estimate_by_service() -> dict[str, Decimal] | None:
    from cloudforge.catalog.loader import load_catalog
    from cloudforge.deployment_review import load
    from cloudforge.deps import ROOT
    from cloudforge.engines_api import price_book
    from cloudforge.review.engine import evaluate_design

    catalog = load_catalog(ROOT / "packages" / "catalog")
    ir = load()
    book = price_book(ir, catalog, "gcp")  # None until a Google price book exists
    cost = evaluate_design(ir, catalog, book, "gcp")[0] if book else None
    if cost is None:
        return None
    totals: dict[str, Decimal] = {}
    for line in cost.lines:
        if line.on_demand is not None:
            totals[line.service] = totals.get(line.service, Decimal(0)) + line.on_demand
    return totals


def main(arguments: list[str]) -> int:
    if len(arguments) != 1:
        print("usage: python -m cloudforge.bill bill.csv", file=sys.stderr)
        return 2
    estimate = estimate_by_service()
    if estimate is None:
        print("CloudForge has no Google Cloud price book yet (it needs a Cloud Billing API key), "
              "so there is no estimate to compare.", file=sys.stderr)  # fmt: skip
        return 2
    print(markdown(compare(estimate, read_bill(Path(arguments[0])))), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
