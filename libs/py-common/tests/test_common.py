from py_common import Person, format_name, greeting, resource_name


def test_format_name() -> None:
    assert format_name(Person("Ada", "Lovelace")) == "Ada Lovelace"


def test_greeting() -> None:
    assert greeting(Person("Ada", "Lovelace")) == "Hello, Ada Lovelace!"


def test_resource_name() -> None:
    assert resource_name("Dev", "API") == "dev-api"
