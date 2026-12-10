"""`deploy.github`, against the fake `gh` in release/fake_gh.py."""

import subprocess
from pathlib import Path

import fake_gh
import pytest

import deploy

NOT_FOUND = "gh: Not Found (HTTP 404)"


@pytest.fixture
def gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> fake_gh.FakeGh:
    return fake_gh.install(tmp_path, monkeypatch)


def test_a_call_without_a_body_is_a_get(gh: fake_gh.FakeGh) -> None:
    gh.answer("api", stdout='{"id": 1}')

    assert deploy.github("/repos/o/r") == {"id": 1}
    assert gh.calls == [{"args": ["api", "--method", "GET", "/repos/o/r"], "stdin": ""}]


def test_a_call_with_a_body_is_a_post_that_sends_it(gh: fake_gh.FakeGh) -> None:
    gh.answer("api", stdout='{"id": 2}')

    assert deploy.github("/repos/o/r/issues", {"title": "t"}) == {"id": 2}
    assert gh.calls == [
        {
            "args": ["api", "--method", "POST", "/repos/o/r/issues", "--input", "-"],
            "stdin": '{"title": "t"}',
        }
    ]


def test_a_method_overrides_the_default(gh: fake_gh.FakeGh) -> None:
    gh.answer("api")

    deploy.github("/repos/o/r/issues/comments/3", {"body": "b"}, method="PATCH")

    assert gh.calls[0]["args"][:3] == ["api", "--method", "PATCH"]


def test_an_empty_body_is_none(gh: fake_gh.FakeGh) -> None:
    gh.answer("api")

    assert deploy.github("/repos/o/r/policies/1", method="DELETE") is None


def test_a_get_that_finds_nothing_is_none(gh: fake_gh.FakeGh) -> None:
    gh.answer("api", exit=1, stderr=NOT_FOUND)

    assert deploy.github("/repos/o/r/environments/e/secrets/S") is None


def test_a_write_that_finds_nothing_raises(gh: fake_gh.FakeGh) -> None:
    gh.answer("api", exit=1, stderr=NOT_FOUND)

    with pytest.raises(subprocess.CalledProcessError) as error:
        deploy.github("/repos/o/r/issues", {"title": "t"})
    assert error.value.stderr == NOT_FOUND
