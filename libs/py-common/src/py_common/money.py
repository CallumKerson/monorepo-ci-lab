"""Money as exact decimal amounts in a currency."""

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

MINOR_UNITS: dict[str, int] = {"GBP": 2, "EUR": 2, "USD": 2, "JPY": 0, "KWD": 3}
SYMBOLS: dict[str, str] = {"GBP": "£", "EUR": "€", "USD": "$", "JPY": "¥"}


class CurrencyMismatch(ValueError):
    pass


@dataclass(frozen=True, order=True)
class Money:
    amount: Decimal
    currency: str = "GBP"

    def __post_init__(self) -> None:
        if self.currency not in MINOR_UNITS:
            raise ValueError(f"unknown currency: {self.currency}")


def quantum(currency: str) -> Decimal:
    return Decimal(1).scaleb(-MINOR_UNITS[currency])


def money(amount: str | int | Decimal, currency: str = "GBP") -> Money:
    """Build Money from a string or number, rounded to the currency's minor unit."""
    try:
        value = Decimal(str(amount).replace(",", "").strip())
    except InvalidOperation as error:
        raise ValueError(f"not an amount: {amount!r}") from error
    return Money(value.quantize(quantum(currency), rounding=ROUND_HALF_EVEN), currency)


def zero(currency: str = "GBP") -> Money:
    return money(0, currency)


def _same_currency(a: Money, b: Money) -> None:
    if a.currency != b.currency:
        raise CurrencyMismatch(f"{a.currency} and {b.currency}")


def add(a: Money, b: Money) -> Money:
    _same_currency(a, b)
    return Money(a.amount + b.amount, a.currency)


def subtract(a: Money, b: Money) -> Money:
    _same_currency(a, b)
    return Money(a.amount - b.amount, a.currency)


def negate(a: Money) -> Money:
    return Money(-a.amount, a.currency)


def multiply(a: Money, factor: Decimal | int | str) -> Money:
    product = a.amount * Decimal(str(factor))
    return Money(product.quantize(quantum(a.currency), rounding=ROUND_HALF_EVEN), a.currency)


def total(amounts: list[Money], currency: str = "GBP") -> Money:
    result = zero(currency)
    for amount in amounts:
        result = add(result, amount)
    return result


def allocate(a: Money, ratios: list[int]) -> list[Money]:
    """Split an amount by ratios without losing a minor unit.

    Remainders go to the first shares, so the parts always sum to the whole.
    """
    if not ratios or any(r < 0 for r in ratios) or sum(ratios) == 0:
        raise ValueError("ratios must be non-negative and not all zero")
    unit = quantum(a.currency)
    units = int(a.amount / unit)
    shares = [units * r // sum(ratios) for r in ratios]
    for i in range(units - sum(shares)):
        shares[i % len(shares)] += 1
    return [Money(Decimal(s) * unit, a.currency) for s in shares]


def convert(a: Money, rate: Decimal | str, currency: str) -> Money:
    return money(a.amount * Decimal(str(rate)), currency)


def format_money(a: Money) -> str:
    sign = "-" if a.amount < 0 else ""
    digits = MINOR_UNITS[a.currency]
    body = f"{abs(a.amount):,.{digits}f}"
    symbol = SYMBOLS.get(a.currency)
    return f"{sign}{symbol}{body}" if symbol else f"{sign}{body} {a.currency}"
