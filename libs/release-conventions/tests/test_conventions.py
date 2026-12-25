import re
import subprocess
from pathlib import Path

import pytest
import release_conventions as conventions


def git(*args: str) -> str:
    return subprocess.run(
        ["git", "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True
    ).stdout


def commit(path: str) -> None:
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(f"{path}\n")
    git("add", path)
    git("commit", "-q", "-m", f"chore: add {path}")


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A repository with two apps, `app` and `other`."""
    monkeypatch.chdir(tmp_path)
    git("init", "-q", "-b", "main")
    git("config", "user.name", "test")
    git("config", "user.email", "test@example.com")
    commit("apps/app/file")
    commit("apps/other/file")


@pytest.mark.parametrize(
    "url", ["git@github.com:owner/lab.git", "https://github.com/owner/lab.git"]
)
def test_the_repository_is_origin_s_without_github_repository(
    repo: None, url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    git("remote", "add", "upstream", "https://github.com/someone/else.git")
    git("remote", "add", "origin", url)

    assert conventions.repository() == "owner/lab"


def test_every_top_level_directory_in_apps_is_an_app(repo: None) -> None:
    # An app group's components, files at the top of apps/ and directories
    # with only untracked files aren't apps of their own.
    commit("apps/group/part/file")
    commit("apps/README.md")
    Path("apps/leftover/node_modules").mkdir(parents=True)
    Path("apps/leftover/node_modules/file").write_text("ignored\n")

    assert conventions.find_apps() == {
        "app": "apps/app",
        "group": "apps/group",
        "other": "apps/other",
    }


@pytest.mark.parametrize(
    ("tasks", "kind", "previews"),
    [
        ({"preview", "deploy"}, "pulumi", True),
        ({"pages"}, "pages", False),
        ({"pages", "preview", "deploy"}, "pages", True),
        ({"deploy"}, None, False),
        ({"preview"}, None, True),
        ({"test"}, None, False),
    ],
)
def test_an_app_deploys_with_preview_and_deploy_tasks_or_a_pages_task(
    tasks: set[str], kind: str | None, previews: bool
) -> None:
    app = conventions.App("app", "apps/app", frozenset(f"//apps/app:{t}" for t in tasks))

    assert (app.kind, app.deployable, app.previews) == (kind, kind is not None, previews)


def test_an_app_ignores_other_projects_tasks() -> None:
    app = conventions.App("app", "apps/app", frozenset({"//apps/other:pages", "//apps/app:test"}))

    assert (app.has("pages"), app.has("test"), app.deployable) == (False, True, False)


def test_apps_have_the_tasks_mise_lists(repo: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(conventions, "task_names", lambda: {"//apps/app:pages"})
    tasks = frozenset({"//apps/app:pages"})

    assert conventions.apps() == {
        "app": conventions.App("app", "apps/app", tasks),
        "other": conventions.App("other", "apps/other", tasks),
    }


def test_emit_prints_json_without_github_output(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    conventions.emit("releases", [{"package": "app"}])
    assert capsys.readouterr().out == '[{"package": "app"}]\n'


def test_emit_writes_github_output_when_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "output"
    out.write_text("earlier=1\n")
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    conventions.emit("releases", [])
    assert capsys.readouterr().out == "[]\n"
    assert out.read_text() == "earlier=1\nreleases=[]\n"


def test_a_tag_gives_back_its_version() -> None:
    tag = conventions.tag("go-cli", "1.2.0")

    assert tag == "go-cli-v1.2.0"
    assert conventions.tag_version("go-cli", tag) == "1.2.0"
    assert re.match(conventions.tag_pattern("go-cli"), tag)


@pytest.mark.parametrize("tag", ["go-v1.2.0", "go-cli-1.2.0", "go-cli-vnext", "x-go-cli-v1.0.0"])
def test_other_tags_are_not_the_app_s(tag: str) -> None:
    # `go` is a prefix of `go-cli`, so the pattern can't match on the name alone.
    assert conventions.tag_version("go-cli", tag) is None
    assert not re.match(conventions.tag_pattern("go-cli"), tag)


def test_a_tag_pattern_escapes_the_name() -> None:
    assert not re.match(conventions.tag_pattern("a.b"), "axb-v1.0.0")


def test_a_tag_commit_is_none_without_the_tag(repo: None) -> None:
    git("tag", "app-v0.1.0")

    assert conventions.tag_commit("app-v0.1.0") == git("rev-parse", "HEAD").strip()
    assert conventions.tag_commit("app-v0.2.0") is None


def test_a_changelog_heading_heads_its_release(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/lab")
    heading = conventions.changelog_heading("app", "1.2.0")

    assert heading == "app [v1.2.0](https://github.com/owner/lab/releases/tag/app-v1.2.0)"
    assert conventions.heads_release(heading, "app", "1.2.0")
    assert not conventions.heads_release(heading, "app", "1.2")
    assert not conventions.heads_release(heading, "ap", "1.2.0")


def test_a_changelog_heading_from_the_release_tasks_names_the_tag() -> None:
    heading = "[app-v1.2.0](https://github.com/owner/lab/releases/tag/app-v1.2.0)"

    assert conventions.heads_release(heading, "app", "1.2.0")
    assert not conventions.heads_release(heading, "app", "1.2")
    assert not conventions.heads_release(heading, "ap", "1.2.0")


def test_changelog_sections_are_each_heading_and_body() -> None:
    changelog = "# Changelog\n\n## app [v0.2.0](url)\n\nNew\n\n## app [v0.1.0](url)\n\nOld\n"

    assert conventions.changelog_sections(changelog) == [
        ("app [v0.2.0](url)", "\nNew\n\n"),
        ("app [v0.1.0](url)", "\nOld\n"),
    ]


def test_a_release_pull_request_names_the_app_and_version() -> None:
    assert conventions.release_branch("app") == "release/app"
    assert conventions.release_title("app", "1.2.0") == "chore(release): app v1.2.0"
