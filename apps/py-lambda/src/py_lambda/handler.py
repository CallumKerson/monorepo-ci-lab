"""AWS Lambda handler. infra/pulumi-py references `handler` by name."""

from typing import Any

from py_common import Person, greeting


def handler(event: dict[str, Any], context: object) -> dict[str, Any]:
    person = Person(event.get("first", ""), event.get("last", ""))
    return {"statusCode": 200, "body": greeting(person)}
