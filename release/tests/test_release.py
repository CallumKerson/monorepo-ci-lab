import subprocess
from pathlib import Path
from typing import Any

import fake_gh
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
    # The repository the changelog links releases in.
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    git("init", "-q", "-b", "main")
    git("config", "user.name", "test")
    git("config", "user.email", "test@example.com")
    for project in GRAPH["projects"]:
        path = project["root"] if project["root"].endswith(".toml") else f"{project['root']}/file"
        commit(path, f"chore: add {project['id']}")
    return release.package_roots(GRAPH, PACKAGES)


@pytest.mark.parametrize(
    "url", ["git@github.com:owner/lab.git", "https://github.com/owner/lab.git"]
)
def test_the_repository_is_origin_s_without_github_repository(
    repo: dict[str, list[str]], url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GITHUB_REPOSITORY")
    git("remote", "add", "upstream", "https://github.com/someone/else.git")
    git("remote", "add", "origin", url)

    assert release.repository() == "owner/lab"


def prepare_on_branch(repo: dict[str, list[str]], name: str) -> str:
    """Prepare `name`'s release on its own branch from main, as the workflow does."""
    return prepare_package_on_branch(name, repo[name], PACKAGES[name])


def prepare_package_on_branch(name: str, roots: list[str], root: str) -> str:
    git("switch", "-q", "-c", f"release/{name}", "main")
    notes = release.prepare(name, roots, root)
    version = release.recorded_version(root)
    git("add", "-A")
    # The title the release workflow gives the pull request and its commit.
    git("commit", "-q", "-m", f"chore(release): {name} v{version}")
    git("switch", "-q", "main")
    return notes


def squash_merge(name: str) -> None:
    """Merge a release branch as GitHub does: one new commit on main."""
    title = git("log", "-1", "--format=%s", f"release/{name}").strip()
    git("merge", "-q", "--squash", f"release/{name}")
    # GitHub adds the pull request number to the title.
    git("commit", "-q", "-m", f"{title} (#1)")
    git("branch", "-q", "-D", f"release/{name}")  # as GitHub does on merge


def tag_releases(packages: dict[str, str] = PACKAGES) -> list[str]:
    """Tag each release that has no tag, as publishing it on GitHub does."""
    existing = set(git("tag", "--list").split())
    new = [r for r in release.releases(packages) if r["tag"] not in existing]
    for r in new:
        git("tag", r["tag"], r["target"])
    return [r["tag"] for r in new]


def merge(name: str) -> None:
    squash_merge(name)
    tag_releases()


def release_and_merge(repo: dict[str, list[str]], name: str) -> str:
    notes = prepare_on_branch(repo, name)
    merge(name)
    return notes


def test_first_release_of_each_package(repo: dict[str, list[str]]) -> None:
    commit("apps/app/file", "feat: first feature")
    commit("apps/other/file", "fix: first fix")

    assert release.plan(repo) == {"app": "0.1.0", "other": "0.1.0"}


def test_changelogs_end_with_one_newline(repo: dict[str, list[str]]) -> None:
    """hk's end-of-file check fails a changelog that ends with a blank line."""
    commit("apps/app/file", "feat: first feature")
    release_and_merge(repo, "app")
    assert not Path("apps/app/CHANGELOG.md").read_text().endswith("\n\n")

    commit("apps/app/file", "fix: second fix")
    release_and_merge(repo, "app")
    changelog = Path("apps/app/CHANGELOG.md").read_text()
    assert changelog.endswith(")\n") and not changelog.endswith("\n\n")
    # The new section stays apart from the one before it.
    assert "\n\n## app [v0.1.0]" in changelog


def test_a_library_change_releases_only_its_dependents(repo: dict[str, list[str]]) -> None:
    commit("apps/app/file", "feat: first feature")
    commit("apps/other/file", "fix: first fix")
    release_and_merge(repo, "app")
    release_and_merge(repo, "other")

    commit("libs/lib/file", "feat(lib): shared helper")

    assert release.plan(repo) == {"app": "0.2.0"}
    notes = release_and_merge(repo, "app")
    assert "Shared helper" in notes
    url = "https://github.com/owner/repo/releases/tag/app-v0.2.0"
    assert f"## app [v0.2.0]({url}) (" in Path("apps/app/CHANGELOG.md").read_text()
    assert notes.startswith("### Features")  # the pull request names the version
    assert release.recorded_version(PACKAGES["app"]) == "0.2.0"
    assert release.recorded_version(PACKAGES["other"]) == "0.1.0"
    assert "app-v0.2.0" in git("tag", "--list").split()


def test_each_package_is_released_when_its_pull_request_merges(
    repo: dict[str, list[str]],
) -> None:
    commit("apps/app/file", "feat: first feature")
    commit("apps/other/file", "fix: first fix")

    release_and_merge(repo, "app")

    assert release.plan(repo) == {"other": "0.1.0"}
    assert git("tag", "--list").split() == ["app-v0.1.0"]


def test_release_pull_requests_do_not_conflict(repo: dict[str, list[str]]) -> None:
    commit("apps/app/file", "feat: first feature")
    commit("apps/other/file", "fix: first fix")
    prepare_on_branch(repo, "app")
    prepare_on_branch(repo, "other")

    merge("app")
    merge("other")

    assert git("tag", "--list").split() == ["app-v0.1.0", "other-v0.1.0"]
    assert release.plan(repo) == {}


def test_prepare_with_nothing_to_release_writes_nothing(repo: dict[str, list[str]]) -> None:
    assert release.prepare("app", repo["app"], PACKAGES["app"]) == ""
    assert git("status", "--porcelain") == ""


def test_prepare_waits_for_a_merged_release_to_be_published(
    repo: dict[str, list[str]],
) -> None:
    commit("apps/app/file", "feat: first feature")
    prepare_on_branch(repo, "app")
    # Merged after the plan, before the prepare: no tag yet.
    squash_merge("app")
    commit("apps/app/file", "fix: after the release")

    assert release.prepare("app", repo["app"], PACKAGES["app"]) == ""
    assert git("status", "--porcelain") == ""

    tag_releases()  # the next run publishes it
    assert "After the release" in release.prepare("app", repo["app"], PACKAGES["app"])
    assert release.recorded_version(PACKAGES["app"]) == "0.1.1"


def test_a_toolset_fix_releases_every_package_that_uses_it(repo: dict[str, list[str]]) -> None:
    commit("toolsets/python.toml", "fix(deps): patch python")

    assert release.plan(repo) == {"app": "0.1.0", "other": "0.1.0"}


def test_non_release_commits_release_nothing(repo: dict[str, list[str]]) -> None:
    commit("apps/app/file", "docs: readme")
    commit("libs/lib/file", "test: more cases")

    assert release.plan(repo) == {}


def test_a_breaking_change_on_0x_bumps_the_minor_version(repo: dict[str, list[str]]) -> None:
    commit("apps/app/file", "fix: first fix")
    release_and_merge(repo, "app")

    commit("apps/app/file", "feat!: new config format")

    assert release.plan(repo) == {"app": "0.2.0"}


@pytest.fixture
def github(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> fake_gh.FakeGh:
    """A fake gh, on which no release exists yet, and an origin to fetch tags from."""
    gh = fake_gh.install(tmp_path_factory.mktemp("gh"), monkeypatch)
    gh.answer("release", "view", exit=1, stderr="release not found\n")
    gh.answer("release", "create")
    remote = tmp_path_factory.mktemp("remote")
    git("init", "-q", "--bare", str(remote))
    git("remote", "add", "origin", str(remote))
    return gh


def created(gh: fake_gh.FakeGh) -> list[dict[str, Any]]:
    """The `gh release create` calls so far."""
    return [call for call in gh.calls if call["args"][:2] == ["release", "create"]]


def test_publish_creates_each_missing_release_once(
    repo: dict[str, list[str]], github: fake_gh.FakeGh
) -> None:
    commit("apps/app/file", "feat: first feature")
    prepare_on_branch(repo, "app")
    squash_merge("app")
    merged = head()
    commit("apps/app/file", "fix: landed before the release run")

    assert release.publish(PACKAGES) == [
        {"package": "app", "version": "0.1.0", "tag": "app-v0.1.0", "commit": merged}
    ]
    [create] = created(github)
    # At the commit the release pull request merged as, not HEAD.
    title = ["--title", "app v0.1.0", "--notes-file", "-"]
    assert create["args"] == ["release", "create", "app-v0.1.0", "--target", merged, *title]
    assert create["stdin"].startswith("### Features")  # the title names the version
    assert "First feature" in create["stdin"]

    # GitHub made the release, and its tag.
    github.answer("release", "view", "app-v0.1.0", stdout='{"tagName":"app-v0.1.0"}')
    git("tag", "app-v0.1.0", merged)
    assert release.publish(PACKAGES) == []
    assert len(created(github)) == 1
    assert release.plan(repo) == {"app": "0.1.1"}


def test_publish_refuses_a_tag_at_another_commit(
    repo: dict[str, list[str]], github: fake_gh.FakeGh
) -> None:
    """GitHub would release the tag's commit, not the release commit."""
    commit("apps/app/file", "feat: first feature")
    commit("apps/other/file", "fix: first fix")
    prepare_on_branch(repo, "app")
    prepare_on_branch(repo, "other")
    git("tag", "-a", "-m", "stray", "app-v0.1.0")  # before the release merged
    squash_merge("app")
    squash_merge("other")

    with pytest.raises(SystemExit, match="app-v0.1.0") as error:
        release.publish(PACKAGES)

    assert "other-v0.1.0" not in str(error.value)
    assert created(github) == []  # none created, not even other's


def test_publish_releases_over_a_tag_at_its_commit(
    repo: dict[str, list[str]], github: fake_gh.FakeGh
) -> None:
    """A tag already at the release commit is the release's own: no clash."""
    commit("apps/app/file", "feat: first feature")
    prepare_on_branch(repo, "app")
    squash_merge("app")
    merged = head()
    # Annotated, so publish must peel the tag to its commit to compare.
    git("tag", "-a", "-m", "pushed early", "app-v0.1.0")

    assert release.publish(PACKAGES) == [
        {"package": "app", "version": "0.1.0", "tag": "app-v0.1.0", "commit": merged}
    ]
    [create] = created(github)
    assert create["args"][3:5] == ["--target", merged]


def test_publish_stops_when_gh_fails_otherwise(
    repo: dict[str, list[str]], github: fake_gh.FakeGh
) -> None:
    """Only a missing release counts as missing, not a failure to look."""
    commit("apps/app/file", "feat: first feature")
    prepare_on_branch(repo, "app")
    squash_merge("app")
    github.answer("release", "view", exit=1, stderr="HTTP 401: Bad credentials\n")

    with pytest.raises(subprocess.CalledProcessError):
        release.publish(PACKAGES)
    assert created(github) == []


def head() -> str:
    return git("rev-parse", "HEAD").strip()


# Each manifest before the first release, the version line the release writes,
# and the lockfile that also records the version (if any) before the release.
MANIFESTS = {
    "pyproject.toml": (
        '[project]\nname = "pkg"\nversion = "0.0.0"\n\n[tool.other]\nversion = "9"\n',
        'version = "0.1.0"',
        "uv.lock",
        '[[package]]\nname = "dep"\nversion = "0.0.0"\n\n'
        '[[package]]\nname = "pkg"\nversion = "0.0.0"\nsource = { editable = "apps/pkg" }\n',
    ),
    "Cargo.toml": (
        '[package]\nname = "pkg"\nversion = "0.0.0"\n\n[dependencies]\nserde = "1"\n',
        'version = "0.1.0"',
        "Cargo.lock",
        'version = 4\n\n[[package]]\nname = "pkg"\nversion = "0.0.0"\n\n'
        '[[package]]\nname = "serde"\nversion = "1.0.0"\n',
    ),
    "package.json": (
        '{\n  "name": "@mono/pkg",\n  "version": "0.0.0",\n  "dependencies": {"x": "1.0.0"}\n}\n',
        '"version": "0.1.0"',
        None,
        "",
    ),
}


@pytest.mark.parametrize("manifest", MANIFESTS)
def test_a_package_with_a_manifest_records_its_version_there(
    repo: dict[str, list[str]], manifest: str
) -> None:
    content, recorded, lockfile, lock = MANIFESTS[manifest]
    Path("apps/pkg").mkdir(parents=True)
    Path(f"apps/pkg/{manifest}").write_text(content)
    if lockfile:
        Path(lockfile).write_text(lock)
    git("add", "-A")
    git("commit", "-q", "-m", "chore: add pkg")
    commit("apps/pkg/file", "feat: first feature")
    packages = {"pkg": "apps/pkg"}

    # The manifest's version before any release is not a release to tag.
    assert release.releases(packages) == []

    prepare_package_on_branch("pkg", ["apps/pkg"], "apps/pkg")
    git("switch", "-q", "release/pkg")
    text = Path(f"apps/pkg/{manifest}").read_text()
    assert recorded in text and '"0.0.0"' not in text
    assert content.replace("0.0.0", "0.1.0", 1) == text  # nothing else changes
    assert not Path("apps/pkg/.release-version").exists()
    if lockfile:
        assert Path(lockfile).read_text() == lock.replace(
            'name = "pkg"\nversion = "0.0.0"', 'name = "pkg"\nversion = "0.1.0"'
        )
    git("switch", "-q", "main")

    squash_merge("pkg")
    assert tag_releases(packages) == ["pkg-v0.1.0"]
    assert release.plan({"pkg": ["apps/pkg"]}) == {}


def test_an_app_group_s_components_follow_its_release_version(
    repo: dict[str, list[str]],
) -> None:
    """.release-version holds an app group's version; its components' manifests follow."""
    for manifest, (content, _, lockfile, lock) in MANIFESTS.items():
        component = Path("apps/group", manifest.split(".")[0])
        component.mkdir(parents=True)
        (component / manifest).write_text(content)
        if lockfile:
            Path(lockfile).write_text(lock)
    git("add", "-A")
    git("commit", "-q", "-m", "chore: add group")
    commit("apps/group/package/file", "feat: first feature")

    prepare_package_on_branch("group", ["apps/group"], "apps/group")
    git("switch", "-q", "release/group")
    assert Path("apps/group/.release-version").read_text() == "0.1.0\n"
    for manifest, (content, _, lockfile, _) in MANIFESTS.items():
        component = Path("apps/group", manifest.split(".")[0])
        assert (component / manifest).read_text() == content.replace("0.0.0", "0.1.0", 1)
        if lockfile:
            assert '"pkg"\nversion = "0.1.0"' in Path(lockfile).read_text()
    git("switch", "-q", "main")


def test_a_cargo_workspace_version_is_refused(repo: dict[str, list[str]]) -> None:
    Path("apps/pkg").mkdir(parents=True)
    Path("apps/pkg/Cargo.toml").write_text('[package]\nname = "pkg"\nversion.workspace = true\n')

    with pytest.raises(SystemExit, match="own version"):
        release.recorded_version("apps/pkg")


def test_release_notes_are_the_changelog_section(repo: dict[str, list[str]]) -> None:
    commit("apps/app/file", "feat: first feature")
    release_and_merge(repo, "app")
    commit("apps/app/file", "fix: second fix")
    release_and_merge(repo, "app")

    notes = release.release_notes("apps/app", "app", "0.1.0")
    assert "First feature" in notes and "Second fix" not in notes
    assert notes.startswith("### Features")  # the body, without the heading
    assert "Second fix" in release.release_notes("apps/app", "app", "0.1.1")


def test_releases_are_the_versions_release_pull_requests_merged(
    repo: dict[str, list[str]],
) -> None:
    commit("apps/app/file", "feat: first feature")
    commit("apps/other/file", "fix: first fix")
    prepare_on_branch(repo, "app")  # not merged yet
    prepare_on_branch(repo, "other")
    squash_merge("other")

    found = release.releases(PACKAGES)
    assert [(r["tag"], r["target"]) for r in found] == [("other-v0.1.0", head())]
    assert "First fix" in found[0]["notes"]


def found_apps(*tasks: str) -> dict[str, release.App]:
    return {name: release.App(name, root, frozenset(tasks)) for name, root in PACKAGES.items()}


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
    app = release.App("app", "apps/app", frozenset(f"//apps/app:{t}" for t in tasks))

    assert (app.kind, app.deployable, app.previews) == (kind, kind is not None, previews)


def test_an_app_ignores_other_projects_tasks() -> None:
    app = found_apps("//apps/other:pages", "//apps/app:test")["app"]

    assert (app.has("pages"), app.has("test"), app.deployable) == (False, True, False)


def test_apps_have_the_tasks_mise_lists(
    repo: dict[str, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(release, "task_names", lambda: {"//apps/app:pages"})

    assert release.apps() == found_apps("//apps/app:pages")


def test_published_lists_the_created_releases_to_build_sign_and_deploy() -> None:
    app = {"package": "app", "version": "0.2.0", "tag": "app-v0.2.0"}
    other = {"package": "other", "version": "0.1.0", "tag": "other-v0.1.0"}
    apps = found_apps(
        "//apps/app:binary",
        "//apps/app:build",
        "//apps/app:preview",
        "//apps/app:deploy",
        "//apps/other:pages",
    )

    assert release.published([app, other], apps) == {
        "assets": [
            {**app, "root": "apps/app", "task": "build"},
            {**app, "root": "apps/app", "task": "binary"},
        ],
        "binary": [{**app, "root": "apps/app", "task": "binary"}],
        "deployable": [{**app, "root": "apps/app"}, {**other, "root": "apps/other"}],
    }
    assert release.published([other], found_apps("//apps/other:test")) == {
        "assets": [],
        "binary": [],
        "deployable": [],
    }


def test_published_doesn_t_deploy_an_app_with_only_a_deploy_task() -> None:
    # check would reject its Deploy pull request (docs/adr/0025).
    created = [{"package": "app", "version": "0.2.0", "tag": "app-v0.2.0"}]

    assert release.published(created, found_apps("//apps/app:deploy"))["deployable"] == []


def test_emit_prints_json_without_github_output(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    release.emit("releases", [{"package": "app"}])
    assert capsys.readouterr().out == '[{"package": "app"}]\n'


def test_emit_writes_github_output_when_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "output"
    out.write_text("earlier=1\n")
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    release.emit("releases", [])
    assert capsys.readouterr().out == "[]\n"
    assert out.read_text() == "earlier=1\nreleases=[]\n"


def test_plan_writes_its_github_output(
    repo: dict[str, list[str]],
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commit("apps/app/file", "feat: first feature")
    out = tmp_path_factory.mktemp("github") / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setattr(release, "project_graph", lambda: GRAPH)
    monkeypatch.setattr("sys.argv", ["release.py", "plan"])

    release.main()

    assert out.read_text() == 'releases=[{"package": "app", "version": "0.1.0"}]\n'


def test_the_package_s_own_scope_is_left_out_of_its_changelog(
    repo: dict[str, list[str]],
) -> None:
    commit("apps/app/file", "feat(app): own scope")
    commit("apps/app/file", "fix(cli): other scope")

    notes = release_and_merge(repo, "app")

    assert "- Own scope (" in notes
    assert "- **cli:** Other scope (" in notes


def test_every_top_level_directory_in_apps_is_an_app(repo: dict[str, list[str]]) -> None:
    # An app group's components, files at the top of apps/ and directories
    # with only untracked files aren't apps of their own.
    commit("apps/group/part/file", "chore: add group")
    commit("apps/README.md", "docs: describe apps")
    Path("apps/leftover/node_modules").mkdir(parents=True)
    Path("apps/leftover/node_modules/file").write_text("ignored\n")

    assert release.find_apps() == {**PACKAGES, "group": "apps/group"}
