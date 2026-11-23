"""Command-line greeter built on py-common."""

import sys

from py_common import Person, greeting


def run(argv: list[str]) -> str:
    first, last = (argv + ["", ""])[:2]
    return greeting(Person(first, last))


def main() -> None:
    print(run(sys.argv[1:]))
