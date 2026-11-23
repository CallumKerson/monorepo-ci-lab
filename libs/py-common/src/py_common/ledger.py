"""A small ledger: parse transactions and summarise them."""

import csv
import io
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from py_common.money import Money, add, money, zero


@dataclass(frozen=True)
class Transaction:
    on: date
    description: str
    amount: Money
    category: str = "uncategorised"


@dataclass(frozen=True)
class ParseError:
    line: int
    message: str


RULES: tuple[tuple[str, str], ...] = (
    ("tesco", "groceries"),
    ("sainsbury", "groceries"),
    ("tfl", "transport"),
    ("trainline", "transport"),
    ("netflix", "subscriptions"),
    ("spotify", "subscriptions"),
    ("salary", "income"),
    ("rent", "housing"),
)


def categorise(description: str, rules: Iterable[tuple[str, str]] = RULES) -> str:
    lowered = description.lower()
    return next((category for keyword, category in rules if keyword in lowered), "uncategorised")


def parse_row(row: dict[str, str], currency: str) -> Transaction:
    on = date.fromisoformat(row["date"].strip())
    description = row["description"].strip()
    if not description:
        raise ValueError("empty description")
    amount = money(row["amount"], currency)
    category = row.get("category", "").strip() or categorise(description)
    return Transaction(on, description, amount, category)


def parse_csv(text: str, currency: str = "GBP") -> tuple[list[Transaction], list[ParseError]]:
    """Parse `date,description,amount[,category]` rows, collecting bad lines."""
    transactions: list[Transaction] = []
    errors: list[ParseError] = []
    reader = csv.DictReader(io.StringIO(text))
    missing = {"date", "description", "amount"} - set(reader.fieldnames or [])
    if missing:
        return [], [ParseError(1, f"missing columns: {', '.join(sorted(missing))}")]
    for line, row in enumerate(reader, start=2):
        try:
            transactions.append(parse_row(row, currency))
        except (ValueError, KeyError) as error:
            errors.append(ParseError(line, str(error)))
    return transactions, errors


def balance(transactions: Iterable[Transaction], currency: str = "GBP") -> Money:
    result = zero(currency)
    for t in transactions:
        result = add(result, t.amount)
    return result


def by_category(transactions: Iterable[Transaction], currency: str = "GBP") -> dict[str, Money]:
    totals: dict[str, Money] = {}
    for t in transactions:
        totals[t.category] = add(totals.get(t.category, zero(currency)), t.amount)
    return dict(sorted(totals.items()))


def by_month(transactions: Iterable[Transaction], currency: str = "GBP") -> dict[str, Money]:
    totals: dict[str, Money] = {}
    for t in transactions:
        key = f"{t.on.year:04d}-{t.on.month:02d}"
        totals[key] = add(totals.get(key, zero(currency)), t.amount)
    return dict(sorted(totals.items()))


def running_balance(transactions: Iterable[Transaction], currency: str = "GBP") -> list[Money]:
    result: list[Money] = []
    current = zero(currency)
    for t in sorted(transactions, key=lambda t: t.on):
        current = add(current, t.amount)
        result.append(current)
    return result


def largest(transactions: Iterable[Transaction], count: int = 3) -> list[Transaction]:
    """The largest outgoings, biggest first."""
    outgoings = [t for t in transactions if t.amount.amount < 0]
    return sorted(outgoings, key=lambda t: t.amount.amount)[:count]


def between(transactions: Iterable[Transaction], start: date, end: date) -> list[Transaction]:
    return [t for t in transactions if start <= t.on <= end]


def savings_rate(transactions: Iterable[Transaction]) -> Decimal:
    """Share of income left after outgoings, as a fraction rounded to 4 places."""
    items = list(transactions)
    income = sum((t.amount.amount for t in items if t.amount.amount > 0), Decimal(0))
    if income == 0:
        return Decimal(0)
    spent = -sum((t.amount.amount for t in items if t.amount.amount < 0), Decimal(0))
    return ((income - spent) / income).quantize(Decimal("0.0001"))
