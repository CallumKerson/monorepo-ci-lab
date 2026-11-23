from decimal import Decimal

import pytest
from py_common.money import (
    CurrencyMismatch,
    Money,
    add,
    allocate,
    convert,
    format_money,
    money,
    multiply,
    negate,
    subtract,
    total,
    zero,
)


@pytest.mark.parametrize(
    ("raw", "currency", "expected"),
    [
        ("12.345", "GBP", "12.34"),
        ("12.355", "GBP", "12.36"),
        ("1,234.5", "GBP", "1234.50"),
        (" 7 ", "USD", "7.00"),
        ("1234.6", "JPY", "1235"),
        ("0.0005", "KWD", "0.000"),
        (3, "EUR", "3.00"),
    ],
)
def test_money_rounds_to_minor_unit(raw: str | int, currency: str, expected: str) -> None:
    assert money(raw, currency).amount == Decimal(expected)


def test_money_rejects_rubbish() -> None:
    with pytest.raises(ValueError, match="not an amount"):
        money("twelve")


def test_unknown_currency() -> None:
    with pytest.raises(ValueError, match="unknown currency"):
        Money(Decimal(1), "XYZ")


def test_arithmetic() -> None:
    a, b = money("10.50"), money("2.25")
    assert add(a, b) == money("12.75")
    assert subtract(a, b) == money("8.25")
    assert negate(a) == money("-10.50")
    assert multiply(a, "0.2") == money("2.10")
    assert total([a, b, b]) == money("15.00")
    assert total([]) == zero()


def test_currencies_do_not_mix() -> None:
    with pytest.raises(CurrencyMismatch):
        add(money(1, "GBP"), money(1, "EUR"))


@pytest.mark.parametrize(
    ("amount", "ratios", "expected"),
    [
        ("100.00", [1, 1, 1], ["33.34", "33.33", "33.33"]),
        ("0.05", [3, 7], ["0.02", "0.03"]),
        ("10.00", [1, 0, 1], ["5.00", "0.00", "5.00"]),
    ],
)
def test_allocate_keeps_every_penny(amount: str, ratios: list[int], expected: list[str]) -> None:
    parts = allocate(money(amount), ratios)
    assert [p.amount for p in parts] == [Decimal(e) for e in expected]
    assert total(parts) == money(amount)


@pytest.mark.parametrize("ratios", [[], [0, 0], [1, -1]])
def test_allocate_rejects_bad_ratios(ratios: list[int]) -> None:
    with pytest.raises(ValueError):
        allocate(money(1), ratios)


def test_convert() -> None:
    assert convert(money("10.00"), "1.1675", "EUR") == money("11.68", "EUR")
    assert convert(money("10.00"), "187.3", "JPY") == money("1873", "JPY")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (money("1234.5"), "£1,234.50"),
        (money("-3", "USD"), "-$3.00"),
        (money("1500", "JPY"), "¥1,500"),
        (money("1.5", "KWD"), "1.500 KWD"),
    ],
)
def test_format_money(value: Money, expected: str) -> None:
    assert format_money(value) == expected
