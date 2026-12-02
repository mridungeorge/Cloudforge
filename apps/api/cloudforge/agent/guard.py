"""Output check: every currency amount and percentage must come from this turn's sources."""

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_FIGURE = re.compile(
    rf"(?:(?:US|AU|A)\$|\$|\b(?:USD|AUD)\s?)\s?(?P<money>{_NUMBER})(?P<k>[kKmM]\b)?"
    rf"|(?P<pct>{_NUMBER})\s?(?:%|percent\b|per cent\b)"
    rf"|(?P<money2>{_NUMBER})(?P<k2>[kKmM])?\s?(?:USD|AUD|dollars)\b"
)
_SCALE = {"k": Decimal(1000), "m": Decimal(1_000_000)}


@dataclass(frozen=True)
class Figure:
    text: str
    value: Decimal
    is_money: bool
    scale: Decimal


def figures(text: str) -> list[Figure]:
    found = []
    for match in _FIGURE.finditer(text):
        raw = match["money"] or match["pct"] or match["money2"]
        scale = _SCALE.get((match["k"] or match["k2"] or "").lower(), Decimal(1))
        found.append(
            Figure(
                text=match.group().strip(),
                value=Decimal(raw.replace(",", "")),
                is_money=match["pct"] is None,
                scale=scale,
            )
        )
    return found


class NumberGuard:
    def __init__(self) -> None:
        self.values: set[Decimal] = set()

    def allow(self, source: str) -> None:
        """Every number in a tool result, the user's message or the design may be quoted."""
        for raw in re.findall(_NUMBER, source):
            self.values.add(Decimal(raw.replace(",", "")))

    def _supported(self, figure: Figure) -> bool:
        if not figure.is_money:
            return figure.value in self.values
        # Money may be rounded to the precision shown; percentages may not.
        step = Decimal(1).scaleb(int(figure.value.as_tuple().exponent))
        return any(
            (value / figure.scale).quantize(step, ROUND_HALF_UP) == figure.value
            for value in self.values
            if value < Decimal("1e15")
        )

    def unsupported(self, text: str) -> list[str]:
        return [f.text for f in figures(text) if not self._supported(f)]
