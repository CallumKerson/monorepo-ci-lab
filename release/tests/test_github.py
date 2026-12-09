"""`release.github`, against a fake `urllib.request.urlopen`."""

import io
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

import pytest

import release


class Response(io.BytesIO):
    def __enter__(self) -> Response:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


def answer(
    monkeypatch: pytest.MonkeyPatch, reply: Callable[[urllib.request.Request], bytes]
) -> list[urllib.request.Request]:
    """Make urlopen answer each request with `reply`; returns the requests sent."""
    sent: list[urllib.request.Request] = []

    def urlopen(request: urllib.request.Request) -> Response:
        sent.append(request)
        return Response(reply(request))

    monkeypatch.setenv("GH_TOKEN", "token")
    monkeypatch.setenv("GITHUB_API_URL", "https://api.example")
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return sent


def not_found(request: urllib.request.Request) -> bytes:
    raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)  # type: ignore[arg-type]


def test_the_method_and_body_are_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    sent = answer(monkeypatch, lambda _: b'{"name": "env"}')

    assert release.github("/env", {"a": 1}, method="PUT") == {"name": "env"}
    assert [(r.get_method(), r.full_url, r.data) for r in sent] == [
        ("PUT", "https://api.example/env", b'{"a": 1}')
    ]


def test_an_empty_body_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    answer(monkeypatch, lambda _: b"")

    assert release.github("/env/policy/1", method="DELETE") is None


def test_a_get_that_finds_nothing_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    answer(monkeypatch, not_found)

    assert release.github("/env") is None


@pytest.mark.parametrize(
    ("body", "method"), [({"a": 1}, "PUT"), ({"a": 1}, None), (None, "DELETE")]
)
def test_a_write_that_finds_nothing_raises(
    monkeypatch: pytest.MonkeyPatch, body: dict[str, int] | None, method: str | None
) -> None:
    answer(monkeypatch, not_found)

    with pytest.raises(urllib.error.HTTPError):
        release.github("/env", body, method=method)
