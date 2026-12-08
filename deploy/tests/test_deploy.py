import subprocess
from pathlib import Path

import pytest

import deploy
import release

# Every app task in the throwaway repository: `shop` deploys with Pulumi,
# `site` is a Pages app, and `tool` has no deploy tasks.
TASKS = {
    "//apps/shop:test",
    "//apps/shop:preview",
    "//apps/shop:deploy",
    "//apps/site:pages",
    "//apps/tool:test",
}
ENVIRONMENTS = """\
order = ["staging", "production"]

[staging]
auto_merge = true
"""


def git(*args: str) -> str:
    return subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def write(path: str, text: str = "") -> None:
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)


def deployment(environment: str, app: str, version: str, stack: bool = True) -> None:
    """Add `app`'s Deployment in `environment`, with its stack config when `stack`."""
    write(f"environments/{environment}/{app}/deployment.toml", f'version = "{version}"\n')
    if stack:
        write(f"environments/{environment}/{app}/Pulumi.{environment}.yaml", "config: {}\n")


def commit_all(message: str) -> None:
    git("add", "-A")
    git("commit", "-q", "-m", message)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repository whose environments pass `check`: the shop in both environments."""
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setattr(release, "task_names", lambda: TASKS)
    git("init", "-q", "-b", "main")
    git("config", "user.name", "test")
    git("config", "user.email", "test@example.com")
    for app in ("shop", "site", "tool"):
        write(f"apps/{app}/file")
    write("environments/environments.toml", ENVIRONMENTS)
    deployment("staging", "shop", "1.1.0")
    deployment("production", "shop", "1.0.0")
    commit_all("chore: add the apps and environments")
    git("tag", "shop-v1.1.0")
    git("tag", "shop-1.0.0")  # the tag form from before tags took a `v`
    return root


def check(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> list[str]:
    """Run `deploy.py check`; the problems it prints, none when it passes."""
    monkeypatch.setattr("sys.argv", ["deploy.py", "check"])
    with pytest.raises(SystemExit) as exit:
        deploy.main()
    problems = capsys.readouterr().err.splitlines()
    assert exit.value.code == (1 if problems else 0)
    return problems


def test_a_valid_tree_passes(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check(monkeypatch, capsys) == []


def test_an_environment_not_in_order_fails(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    deployment("qa", "shop", "1.1.0")

    assert check(monkeypatch, capsys) == [
        "environments/qa/shop: environment qa isn't in environments.toml's order"
    ]


def test_a_directory_for_something_that_isn_t_an_app_fails(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    deployment("staging", "shpo", "1.1.0")

    assert check(monkeypatch, capsys) == ["environments/staging/shpo: shpo isn't an app"]


def test_an_app_that_isn_t_deployable_fails(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    deployment("staging", "tool", "1.0.0")
    git("tag", "tool-v1.0.0")

    assert check(monkeypatch, capsys) == [
        "environments/staging/tool: tool isn't deployable"
        " (it needs `preview` and `deploy` tasks, or a `pages` task)"
    ]


def test_a_pulumi_app_without_its_stack_config_fails(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    Path("environments/production/shop/Pulumi.production.yaml").unlink()

    assert check(monkeypatch, capsys) == [
        "environments/production/shop: Pulumi.production.yaml is missing"
    ]


def test_a_pages_app_needs_no_stack_config(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    deployment("production", "site", "2.0.0", stack=False)
    git("tag", "site-v2.0.0")

    assert check(monkeypatch, capsys) == []


def test_a_version_with_no_release_tag_fails(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    deployment("staging", "shop", "1.2.0")

    assert check(monkeypatch, capsys) == [
        "environments/staging/shop: shop 1.2.0 has no release tag (shop-v1.2.0)"
    ]


def test_a_tag_only_the_origin_has_counts(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # CI's test jobs check out one commit, without tags.
    origin = tmp_path / "origin.git"
    git("clone", "-q", "--bare", str(repo), str(origin))
    git("-C", str(origin), "tag", "shop-v1.2.0", "main")
    git("remote", "add", "origin", str(origin))
    deployment("staging", "shop", "1.2.0")

    assert check(monkeypatch, capsys) == []


def test_a_deployment_without_a_version_fails(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write("environments/staging/shop/deployment.toml", "auto_merge = false\n")

    assert check(monkeypatch, capsys) == [
        "environments/staging/shop: deployment.toml has no version"
    ]


def test_a_deployable_app_with_no_deployment_fails(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for environment in ("staging", "production"):
        for file in Path(f"environments/{environment}/shop").iterdir():
            file.unlink()
        Path(f"environments/{environment}/shop").rmdir()

    assert check(monkeypatch, capsys) == [
        "apps/shop: shop has `preview` and `deploy` tasks but no Deployment in environments/"
    ]


def test_every_problem_is_reported(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    deployment("qa", "shop", "1.1.0")
    deployment("staging", "shpo", "1.1.0")

    assert check(monkeypatch, capsys) == [
        "environments/qa/shop: environment qa isn't in environments.toml's order",
        "environments/staging/shpo: shpo isn't an app",
    ]
