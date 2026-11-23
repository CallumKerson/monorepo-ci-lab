"""Render a ledger summary as plain text."""

from py_common.ledger import Transaction, balance, by_category, largest, parse_csv, savings_rate
from py_common.money import format_money


def summary(transactions: list[Transaction]) -> list[str]:
    lines = [f"Balance: {format_money(balance(transactions))}"]
    lines += [
        f"  {category:<15} {format_money(amount):>12}"
        for category, amount in by_category(transactions).items()
    ]
    lines += [f"Largest: {t.description} ({format_money(t.amount)})" for t in largest(transactions)]
    lines.append(f"Saved: {savings_rate(transactions) * 100:.1f}%")
    return lines


def report(text: str) -> tuple[str, int]:
    """The report and an exit code: 1 if any line failed to parse."""
    transactions, errors = parse_csv(text)
    lines = summary(transactions) + [f"line {e.line}: {e.message}" for e in errors]
    return "\n".join(lines), 1 if errors else 0
