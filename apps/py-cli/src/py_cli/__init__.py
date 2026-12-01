"""Command-line greeter built on py-common."""

import click
from py_common import Person, greeting


def run(argv: list[str]) -> str:
    first, last = (argv + ["", ""])[:2]
    return greeting(Person(first, last))


@click.command()
@click.argument("names", nargs=-1)
def main(names: tuple[str, ...]) -> None:
    """Greet someone by their first and last NAMES."""
    click.echo(run(list(names)))
