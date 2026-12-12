"""`release_conventions.gh`, against the fake `gh` in release_conventions.fake_gh."""

import subprocess
from pathlib import Path

import pytest
import release_conventions as conventions
from release_conventions import fake_gh


@pytest.fixture
def gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> fake_gh.FakeGh:
    return fake_gh.install(tmp_path, monkeypatch)


def test_gh_sends_its_arguments_and_input(gh: fake_gh.FakeGh) -> None:
    gh.answer("api", stdout='{"id": 1}')

    assert (
        conventions.gh("api", "/repos/o/r/issues", "--input", "-", input='{"a": 1}') == '{"id": 1}'
    )
    assert gh.calls == [{"args": ["api", "/repos/o/r/issues", "--input", "-"], "stdin": '{"a": 1}'}]


def test_the_longest_matching_answer_wins(gh: fake_gh.FakeGh) -> None:
    gh.answer("release", "view", exit=1, stderr="release not found")
    gh.answer("release", "view", "app-v1.0.0", stdout="found")

    assert conventions.gh("release", "view", "app-v1.0.0") == "found"
    with pytest.raises(subprocess.CalledProcessError) as error:
        conventions.gh("release", "view", "app-v2.0.0")
    assert error.value.stderr == "release not found"


def test_a_failure_says_why(gh: fake_gh.FakeGh) -> None:
    gh.answer("api", exit=1, stderr="gh: Bad credentials (HTTP 401)\n")

    with pytest.raises(subprocess.CalledProcessError) as error:
        conventions.gh("api", "user")
    assert error.value.__notes__ == ["gh: Bad credentials (HTTP 401)"]
    assert error.value.stderr == "gh: Bad credentials (HTTP 401)\n"


def test_a_call_with_no_answer_fails(gh: fake_gh.FakeGh) -> None:
    with pytest.raises(subprocess.CalledProcessError, match="exit status 1") as error:
        conventions.gh("pr", "list")
    assert "no answer for ['pr', 'list']" in error.value.stderr


def test_gh_turns_colour_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """CI forces colour, and escape codes in gh's output break parsing it."""
    envs: list[dict[str, str]] = []
    monkeypatch.setattr(conventions, "run", lambda *_, env, input: envs.append(env) or "")

    conventions.gh("api", "user")

    # gh keeps colour only for a CLICOLOR_FORCE other than 0.
    assert envs == [{"NO_COLOR": "1", "CLICOLOR_FORCE": "0"}]
