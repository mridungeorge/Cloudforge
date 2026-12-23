"""Estimate against the real bill (NFR-05): each service is compared, and services on only one
side are named instead of hidden in the totals."""

from decimal import Decimal
from pathlib import Path

import pytest
from cloudforge.bill import compare, main, markdown, read_bill


def test_each_service_shows_its_difference_and_one_sided_services_are_named() -> None:
    rows = compare(
        {"Compute Engine": Decimal("50"), "Cloud Armor": Decimal("6")},
        {"Compute Engine": Decimal("55"), "Cloud Logging": Decimal("1.5")},
    )
    text = markdown(rows)
    assert "| Compute Engine | 50.00 | 55.00 | 10.0% |" in text
    assert "| Cloud Armor | 6.00 | - | in the design, not billed |" in text
    assert "| Cloud Logging | - | 1.50 | billed, not in the estimate |" in text
    assert "| **Total** | 56.00 | 56.50 | |" in text


def test_the_bill_needs_service_and_cost_columns(tmp_path: Path) -> None:
    good = tmp_path / "bill.csv"
    good.write_text("service,cost,credits\nCompute Engine,40.10,-40.10\nCompute Engine,1,0\n")
    assert read_bill(good) == {"Compute Engine": Decimal("41.10")}
    bad = tmp_path / "bad.csv"
    bad.write_text("Service description,Cost ($)\nCompute Engine,1\n")
    with pytest.raises(ValueError, match="service and cost"):
        read_bill(bad)


def test_it_compares_with_the_google_estimate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bill = tmp_path / "bill.csv"
    bill.write_text("service,cost\nCompute Engine,80\n")
    assert main([str(bill)]) == 0
    row = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("| Compute Engine"))
    assert "| 80.00 |" in row and row.endswith("% |")


def test_with_no_google_price_book_it_refuses_to_compare(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("cloudforge.bill.estimate_by_service", lambda: None)
    bill = tmp_path / "bill.csv"
    bill.write_text("service,cost\nCompute Engine,1\n")
    assert main([str(bill)]) == 2
