import subprocess
from pathlib import Path
from typing import Any

import pytest

import release

GRAPH: dict[str, list[dict[str, Any]]] = {
    "projects": [
        {"id": "app", "root": "apps/app", "dependencies": ["lib"]},
        {"id": "other", "root": "apps/other", "dependencies": ["toolset"]},
        {"id": "lib", "root": "libs/lib", "dependencies": ["toolset"]},
        {"id": "toolset", "root": "toolsets/python.toml", "dependencies": []},
    ]
}
PACKAGES = {"app": "apps/app", "other": "apps/other"}


def test_dependency_roots_are_transitive() -> None:
    assert release.dependency_roots(GRAPH, "apps/app") == ["libs/lib", "toolsets/python.toml"]


def test_dependency_roots_of_a_project_with_none() -> None:
    assert release.dependency_roots(GRAPH, "toolsets/python.toml") == []


def test_include_args_match_a_root_file_and_a_root_directory() -> None:
    assert release.include_args(["libs/lib"]) == [
        "--include-path",
        "libs/lib",
        "--include-path",
        "libs/lib/**",
    ]


def test_missing_tags_skips_existing_ones() -> None:
    manifest = {"app": "0.2.0", "other": "0.1.0"}
    assert release.missing_tags(manifest, ["other-0.1.0", "app-0.1.0"]) == ["app-0.2.0"]


def git(*args: str) -> str:
    return subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def commit(path: str, message: str) -> None:
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("a") as f:
        f.write(f"{message}\n")
    git("add", path)
    git("commit", "-q", "-m", message)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, list[str]]:
    """A repository with GRAPH's projects; returns each package's roots."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(release, "MANIFEST", tmp_path / "manifest.json")
    git("init", "-q", "-b", "main")
    git("config", "user.name", "test")
    git("config", "user.email", "test@example.com")
    for project in GRAPH["projects"]:
        path = project["root"] if project["root"].endswith(".toml") else f"{project['root']}/file"
        commit(path, f"chore: add {project['id']}")
    return release.package_roots(GRAPH, PACKAGES)


def release_and_merge(roots: dict[str, list[str]]) -> str:
    notes = release.prepare(roots, PACKAGES)
    git("add", "-A")
    git("commit", "-q", "-m", "chore(release): release packages")
    release.tag()
    return notes


def test_first_release_of_each_package(repo: dict[str, list[str]]) -> None:
    commit("apps/app/file", "feat: first feature")
    commit("apps/other/file", "fix: first fix")

    assert release.plan(repo) == {"app": "0.1.0", "other": "0.1.0"}


def test_a_library_change_releases_only_its_dependents(repo: dict[str, list[str]]) -> None:
    commit("apps/app/file", "feat: first feature")
    commit("apps/other/file", "fix: first fix")
    release_and_merge(repo)

    commit("libs/lib/file", "feat(lib): shared helper")
    notes = release_and_merge(repo)

    assert release.load_manifest() == {"app": "0.2.0", "other": "0.1.0"}
    assert "Shared helper" in notes
    assert "## app-0.2.0" in Path("apps/app/CHANGELOG.md").read_text()
    assert "app-0.2.0" in git("tag", "--list").split()


def test_a_toolset_fix_releases_every_package_that_uses_it(repo: dict[str, list[str]]) -> None:
    commit("toolsets/python.toml", "fix(deps): patch python")

    assert release.plan(repo) == {"app": "0.1.0", "other": "0.1.0"}


def test_non_release_commits_release_nothing(repo: dict[str, list[str]]) -> None:
    commit("apps/app/file", "docs: readme")
    commit("libs/lib/file", "test: more cases")

    assert release.plan(repo) == {}


def test_a_breaking_change_on_0x_bumps_the_minor_version(repo: dict[str, list[str]]) -> None:
    commit("apps/app/file", "fix: first fix")
    release_and_merge(repo)

    commit("apps/app/file", "feat!: new config format")

    assert release.plan(repo) == {"app": "0.2.0"}


def test_tag_is_idempotent(repo: dict[str, list[str]]) -> None:
    commit("apps/app/file", "feat: first feature")
    release_and_merge(repo)

    assert release.tag() == []
    assert release.plan(repo) == {}
