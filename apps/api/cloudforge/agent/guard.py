"""Output check: every currency amount and percentage must come from this turn's sources."""

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

# The middle form is a decimal comma, as in 99,75 % or 35,03 USD.
_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+,\d{1,2}(?!\d)|\d+(?:\.\d+)?"
_COMMA = re.compile(r"\d+,\d{1,2}")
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


def _decimal(raw: str) -> Decimal:
    return Decimal(raw.replace(",", "." if _COMMA.fullmatch(raw) else ""))


def figures(text: str) -> list[Figure]:
    found = []
    for match in _FIGURE.finditer(text):
        raw = match["money"] or match["pct"] or match["money2"]
        scale = _SCALE.get((match["k"] or match["k2"] or "").lower(), Decimal(1))
        found.append(
            Figure(
                text=match.group().strip(),
                value=_decimal(raw),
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
            self.values.add(_decimal(raw))

    def _supported(self, figure: Figure) -> bool:
        if not figure.is_money:
            # 99,750 % can only be a decimal comma: no percentage runs to thousands here.
            as_decimal = figure.value / 1000 if "," in figure.text else figure.value
            return figure.value in self.values or as_decimal in self.values
        # Money may be rounded to the precision shown; percentages may not.
        step = Decimal(1).scaleb(int(figure.value.as_tuple().exponent))
        return any(
            (value / figure.scale).quantize(step, ROUND_HALF_UP) == figure.value
            for value in self.values
            if value < Decimal("1e15")
        )

    def unsupported(self, text: str) -> list[str]:
        return [f.text for f in figures(text) if not self._supported(f)]
