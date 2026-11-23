import base64

import pytest
from py_lambda.ledger_import import MAX_BYTES, handler

CSV = (
    "date,description,amount\n"
    "2026-03-01,Salary,2000\n"
    "2026-03-02,Tesco,-80.25\n"
    "2026-04-01,Rent,-900\n"
)


def test_summarises_a_ledger() -> None:
    result = handler({"body": CSV}, None)
    assert result["statusCode"] == 200
    body = result["body"]
    assert body["transactions"] == 3
    assert body["categories"] == {
        "groceries": "-£80.25",
        "housing": "-£900.00",
        "income": "£2,000.00",
    }
    assert body["months"] == {"2026-03": "£1,919.75", "2026-04": "-£900.00"}
    assert body["savings_rate"] == "0.5099"
    assert body["errors"] == []


def test_accepts_base64_and_currency() -> None:
    event = {
        "body": base64.b64encode(CSV.encode()).decode(),
        "isBase64Encoded": True,
        "queryStringParameters": {"currency": "EUR"},
    }
    assert handler(event, None)["body"]["categories"]["income"] == "€2,000.00"


def test_keeps_good_lines_and_reports_bad_ones() -> None:
    body = handler({"body": CSV + "bad,line,x\n"}, None)["body"]
    assert body["transactions"] == 3
    assert [e["line"] for e in body["errors"]] == [5]


@pytest.mark.parametrize(
    ("event", "status"),
    [
        ({"body": "!!!", "isBase64Encoded": True}, 400),
        ({"body": "x" * (MAX_BYTES + 1)}, 413),
        ({"body": "date,description,amount\nnope,x,1\n"}, 422),
        ({"body": "a,b\n"}, 422),
        ({"body": CSV, "queryStringParameters": {"currency": "XYZ"}}, 400),
    ],
)
def test_rejects_bad_input(event: dict, status: int) -> None:
    assert handler(event, None)["statusCode"] == status
