"""A tiny agent harness: runs tools in order and records the transcript."""

from collections.abc import Callable

Tool = Callable[[str], str]


def run_tools(tools: list[Tool], prompt: str) -> list[str]:
    transcript: list[str] = []
    message = prompt
    for tool in tools:
        message = tool(message)
        transcript.append(message)
    return transcript


def shout(text: str) -> str:
    return text.upper()


def reverse(text: str) -> str:
    return text[::-1]
