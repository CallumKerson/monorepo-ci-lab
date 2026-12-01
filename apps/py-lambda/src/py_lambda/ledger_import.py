"""A Lambda that imports a ledger CSV and returns its summary as JSON-ready data."""

import base64
import binascii
from typing import Any

from aws_lambda_powertools import Logger
from aws_lambda_powertools.utilities.typing import LambdaContext
from py_common.ledger import by_category, by_month, parse_csv, savings_rate
from py_common.money import MINOR_UNITS, format_money

MAX_BYTES = 1_000_000

logger = Logger(service="ledger-import")


def _body(event: dict[str, Any]) -> str:
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        return base64.b64decode(raw, validate=True).decode("utf-8")
    return str(raw)


def response(status: int, body: dict[str, Any]) -> dict[str, Any]:
    return {"statusCode": status, "body": body}


def handler(event: dict[str, Any], context: LambdaContext | None) -> dict[str, Any]:
    try:
        text = _body(event)
    except binascii.Error, UnicodeDecodeError:
        return response(400, {"error": "body is not valid base64 UTF-8"})
    if len(text.encode()) > MAX_BYTES:
        return response(413, {"error": f"ledger is larger than {MAX_BYTES} bytes"})
    currency = (event.get("queryStringParameters") or {}).get("currency", "GBP")
    if currency not in MINOR_UNITS:
        return response(400, {"error": f"unknown currency: {currency}"})
    transactions, errors = parse_csv(text, currency)
    logger.info(
        "Imported a ledger",
        extra={"currency": currency, "transactions": len(transactions), "errors": len(errors)},
    )
    if errors and not transactions:
        return response(422, {"errors": [{"line": e.line, "message": e.message} for e in errors]})
    return response(
        200,
        {
            "transactions": len(transactions),
            "categories": {
                k: format_money(v) for k, v in by_category(transactions, currency).items()
            },
            "months": {k: format_money(v) for k, v in by_month(transactions, currency).items()},
            "savings_rate": str(savings_rate(transactions)),
            "errors": [{"line": e.line, "message": e.message} for e in errors],
        },
    )
