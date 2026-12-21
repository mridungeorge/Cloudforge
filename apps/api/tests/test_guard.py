"""No currency amount or percentage reaches the user unless a tool produced it. Covers NFR-15."""

from cloudforge.agent.guard import NumberGuard, figures


def guard(*sources: str) -> NumberGuard:
    g = NumberGuard()
    for source in sources:
        g.allow(source)
    return g


def test_figures_finds_money_and_percentages() -> None:
    found = figures("About US$1,234.50 a month ($2k a year), 99.95% or 99.9 percent, 50 USD.")
    assert [f.text for f in found] == ["US$1,234.50", "$2k", "99.95%", "99.9 percent", "50 USD"]
    assert figures("3 zones, port 443, 2 vCPU") == []


def test_numbers_from_tool_json_are_allowed() -> None:
    g = guard('{"totals":{"on_demand":"745.37"},"composite_pct":"99.730","target_pct":99.95}')
    assert g.unsupported("It costs $745.37, about $745, at 99.73% against 99.95%.") == []


def test_invented_numbers_are_caught() -> None:
    g = guard('{"on_demand":"745.37","composite_pct":"99.730"}')
    assert g.unsupported("That is $800 a month with 99.99% uptime.") == ["$800", "99.99%"]


def test_percentages_are_not_rounded_up() -> None:
    g = guard('{"composite_pct":"99.890"}')
    assert g.unsupported("99.9%") == ["99.9%"]


def test_thousands_suffix_and_separators() -> None:
    g = guard("budget 3000 and 12500.00")
    assert g.unsupported("$3,000, $3k and $12.5k") == []


def test_decimal_commas_are_read_as_decimals() -> None:
    guard = NumberGuard()
    guard.allow('{"composite_pct": 99.75, "monthly_usd": "35.03", "path": 99.8}')
    fine = "Disponibilidad 99,75 % (99,750 %), ruta 99,80 %, coste 35,03 USD."
    assert guard.unsupported(fine) == []
    assert guard.unsupported("Llega a 99,95 % por 36,03 USD.") == ["99,95 %", "36,03 USD"]


def test_thousands_are_not_read_as_decimals_in_money() -> None:
    guard = NumberGuard()
    guard.allow("4.2")
    assert guard.unsupported("It costs $4,200 a month.") == ["$4,200"]
