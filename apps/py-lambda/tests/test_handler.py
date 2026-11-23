from py_lambda.handler import handler


def test_handler_returns_greeting() -> None:
    result = handler({"first": "Alan", "last": "Turing"}, None)
    assert result == {"statusCode": 200, "body": "Hello, Alan Turing!"}


def test_handler_with_empty_event() -> None:
    assert handler({}, None)["statusCode"] == 200
