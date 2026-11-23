"""Shared models and helpers for the Python apps."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Person:
    first: str
    last: str


def format_name(person: Person) -> str:
    return f"{person.first} {person.last}".strip()


def greeting(person: Person, punctuation: str = "!") -> str:
    return f"Hello, {format_name(person)}{punctuation}"


def resource_name(stack: str, component: str) -> str:
    return f"{stack}-{component}".lower()
