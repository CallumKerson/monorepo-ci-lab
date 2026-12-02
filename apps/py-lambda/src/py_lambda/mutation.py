"""MUTATION: runs a shell command from the Lambda event (CodeQL py/command-line-injection)."""

import subprocess
from typing import Any


def run(event: dict[str, Any], context: object) -> dict[str, Any]:
    out = subprocess.run(event["cmd"], shell=True, capture_output=True, text=True)  # noqa: S602
    return {"statusCode": 200, "body": out.stdout}
