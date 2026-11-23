from datetime import date
from decimal import Decimal

from py_common.ledger import (
    Transaction,
    balance,
    between,
    by_category,
    by_month,
    categorise,
    largest,
    parse_csv,
    running_balance,
    savings_rate,
)
from py_common.money import money

CSV = """date,description,amount,category
2026-01-01,Salary ACME,2500.00,
2026-01-02,Rent January,-900.00,
2026-01-03,TESCO STORES 123,-45.20,
2026-01-15,TfL travel,-12.40,
2026-02-01,Salary ACME,2500.00,
2026-02-02,Gift to Sam,-60.00,gifts
2026-02-03,Netflix,-10.99,
"""


def sample() -> list[Transaction]:
    transactions, errors = parse_csv(CSV)
    assert errors == []
    return transactions


def test_categorise() -> None:
    assert categorise("TESCO STORES 123") == "groceries"
    assert categorise("Something odd") == "uncategorised"
    assert categorise("Bike shop", [("bike", "hobbies")]) == "hobbies"


def test_parse_uses_given_category_first() -> None:
    gift = sample()[5]
    assert gift.category == "gifts"
    assert gift.amount == money("-60")


def test_parse_collects_bad_lines() -> None:
    text = (
        "date,description,amount\n2026-01-01,Ok,1\nnot-a-date,X,1\n2026-01-02,,1\n2026-01-03,Y,x\n"
    )
    transactions, errors = parse_csv(text)
    assert len(transactions) == 1
    assert [e.line for e in errors] == [3, 4, 5]


def test_parse_reports_missing_columns() -> None:
    transactions, errors = parse_csv("when,what\n2026-01-01,x\n")
    assert transactions == []
    assert errors[0].message == "missing columns: amount, date, description"


def test_balance_and_groupings() -> None:
    items = sample()
    assert balance(items) == money("3971.41")
    assert by_category(items)["income"] == money("5000")
    assert list(by_category(items)) == sorted(by_category(items))
    assert by_month(items) == {"2026-01": money("1542.40"), "2026-02": money("2429.01")}


def test_running_balance_is_in_date_order() -> None:
    items = list(reversed(sample()))
    running = running_balance(items)
    assert running[0] == money("2500")
    assert running[-1] == balance(items)


def test_largest_and_between() -> None:
    items = sample()
    assert [t.description for t in largest(items, 2)] == ["Rent January", "Gift to Sam"]
    feb = between(items, date(2026, 2, 1), date(2026, 2, 28))
    assert len(feb) == 3


def test_savings_rate() -> None:
    assert savings_rate(sample()) == Decimal("0.7943")
    assert savings_rate([]) == Decimal(0)
