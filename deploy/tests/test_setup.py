"""`deploy.py setup <environment> <app>`, against a fake GitHub that keeps
its environments and branch policies, and a fake `mise` that records the
tasks it's asked to run."""

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from test_deploy import TASKS, repo, write  # noqa: F401 (repo is a fixture)

import deploy
import release

REPOSITORY = "owner/lab"
PREFIX = f"/repos/{REPOSITORY}/environments/"
ENVIRONMENTS = """\
order = ["staging", "production"]

[staging]
auto_merge = true
branches = ["main"]

[production]
auto_merge = false
branches = ["main"]
"""
RESTRICTED = {"protected_branches": False, "custom_branch_policies": True}


class FakeGitHub:
    """GitHub's environments API, in memory: each environment's
    deployment_branch_policy and its branch policies."""

    def __init__(self) -> None:
        self.environments: dict[str, dict[str, Any]] = {}
        self.requests: list[tuple[str, str, Any]] = []
        self.tokens: set[str] = set()
        self.next_id = 1

    def add(self, name: str, policy: Mapping[str, bool] | None, branches: list[str]) -> None:
        self.environments[name] = {"policy": policy, "branches": {}}
        for branch in branches:
            self.environments[name]["branches"][self.next_id] = branch
            self.next_id += 1

    def branches(self, name: str) -> list[str]:
        return sorted(self.environments[name]["branches"].values())

    def __call__(
        self, path: str, body: Mapping[str, Any] | None = None, method: str | None = None
    ) -> Any:
        method = method or ("GET" if body is None else "POST")
        self.requests.append((method, path, body))
        self.tokens.add(os.environ["GH_TOKEN"])
        name, _, rest = path.removeprefix(PREFIX).partition("/")
        environment = self.environments.get(name)
        if not rest:
            if method == "PUT":
                assert body is not None
                if environment is None:
                    self.add(name, None, [])
                self.environments[name]["policy"] = body["deployment_branch_policy"]
                return {"name": name}
            if environment is None:
                return None
            return {"name": name, "deployment_branch_policy": environment["policy"]}
        assert environment is not None and environment["policy"] == RESTRICTED
        policies = environment["branches"]
        if method == "GET":
            return {
                "total_count": len(policies),
                "branch_policies": [
                    {"id": id, "name": branch, "type": "branch"} for id, branch in policies.items()
                ],
            }
        if method == "POST":
            assert body is not None and body["type"] == "branch"
            policies[self.next_id] = body["name"]
            self.next_id += 1
            return {"id": self.next_id - 1, "name": body["name"], "type": "branch"}
        assert method == "DELETE"
        del policies[int(rest.removeprefix("deployment-branch-policies/"))]
        return None

    def writes(self) -> list[tuple[str, str, Any]]:
        return [r for r in self.requests if r[0] != "GET"]


@pytest.fixture
def github(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:  # noqa: F811
    """The fake GitHub, with environments.toml as the lab has it, a token
    from the user's `gh` login, and a fake `mise` on PATH."""
    write("environments/environments.toml", ENVIRONMENTS)
    fake = FakeGitHub()
    monkeypatch.setattr(release, "github", fake)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPOSITORY)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    bin = tmp_path / "bin"
    bin.mkdir()
    script(bin / "gh", 'test "$*" = "auth token" && echo gh-login-token')
    script(bin / "mise", '{ echo "$*"; env | grep "^DEPLOY_" | sort; } >> "$MISE_LOG"')
    monkeypatch.setenv("MISE_LOG", str(tmp_path / "mise.log"))
    monkeypatch.setenv("PATH", f"{bin}{os.pathsep}{os.environ['PATH']}")
    return fake


def script(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def setup(monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    monkeypatch.setattr("sys.argv", ["deploy.py", "setup", *args])
    deploy.main()


def test_an_app_with_a_preview_task_gets_both_github_environments(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup(monkeypatch, "production", "shop")

    assert github.environments.keys() == {"shop-production", "shop-production-preview"}
    assert github.environments["shop-production"]["policy"] == RESTRICTED
    assert github.branches("shop-production") == ["main"]
    assert github.environments["shop-production-preview"]["policy"] is None


def test_a_rerun_changes_nothing(github: FakeGitHub, monkeypatch: pytest.MonkeyPatch) -> None:
    setup(monkeypatch, "production", "shop")
    github.requests.clear()

    setup(monkeypatch, "production", "shop")

    assert github.writes() == []


def test_a_rerun_puts_back_what_drifted(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    github.add("shop-staging", None, [])
    github.add("shop-staging-preview", RESTRICTED, ["main"])

    setup(monkeypatch, "staging", "shop")

    assert github.environments["shop-staging"]["policy"] == RESTRICTED
    assert github.branches("shop-staging") == ["main"]
    assert github.environments["shop-staging-preview"]["policy"] is None


def test_a_pages_app_gets_only_its_deploy_environment(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup(monkeypatch, "production", "site")

    assert github.environments.keys() == {"site-production"}
    assert github.environments["site-production"]["policy"] == RESTRICTED
    assert github.branches("site-production") == ["main"]


def test_branch_rules_come_from_environments_toml(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        "environments/environments.toml",
        ENVIRONMENTS.replace(
            '[staging]\nauto_merge = true\nbranches = ["main"]', "[staging]"
        ).replace('branches = ["main"]', 'branches = ["main", "hotfix"]'),
    )
    github.add("shop-production", RESTRICTED, ["main", "old"])

    setup(monkeypatch, "production", "shop")
    setup(monkeypatch, "staging", "shop")

    assert github.branches("shop-production") == ["hotfix", "main"]
    # Staging lists no branches, so any branch may deploy.
    assert github.environments["shop-staging"]["policy"] is None


def test_the_app_s_setup_task_runs_with_the_deployment_s_variables(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(release, "task_names", lambda: TASKS | {"//apps/shop:setup"})

    with pytest.raises(SystemExit) as exit:
        setup(monkeypatch, "staging", "shop")

    assert exit.value.code == 0

    assert (tmp_path / "mise.log").read_text().splitlines() == [
        "run //apps/shop:setup",
        "DEPLOY_ENVIRONMENT=staging",
        "DEPLOY_GITHUB_ENVIRONMENT=shop-staging",
        "DEPLOY_PREVIEW_GITHUB_ENVIRONMENT=shop-staging-preview",
    ]


def test_an_app_without_a_setup_task_runs_none(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup(monkeypatch, "staging", "shop")

    assert not (tmp_path / "mise.log").exists()


def test_github_calls_use_the_gh_login_and_never_print_it(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    setup(monkeypatch, "staging", "shop")

    assert github.tokens == {"gh-login-token"}
    printed = capsys.readouterr()
    assert "gh-login-token" not in printed.out + printed.err


@pytest.mark.parametrize(
    ("environment", "app", "message"),
    [
        ("qa", "shop", "environment qa isn't in environments.toml's order"),
        ("staging", "shpo", "shpo isn't an app"),
        (
            "staging",
            "tool",
            "tool isn't deployable (it needs `preview` and `deploy` tasks, or a `pages` task)",
        ),
    ],
)
def test_setup_refuses_what_it_can_t_deploy(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch, environment: str, app: str, message: str
) -> None:
    with pytest.raises(SystemExit) as exit:
        setup(monkeypatch, environment, app)

    assert exit.value.code == message
    assert github.requests == []


def test_setup_refuses_an_empty_branch_list(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        "environments/environments.toml",
        ENVIRONMENTS.replace('branches = ["main"]', "branches = []"),
    )

    with pytest.raises(SystemExit) as exit:
        setup(monkeypatch, "production", "shop")

    assert exit.value.code == (
        "production's `branches` in environments.toml is empty, so no branch could deploy:"
        " list at least one, or remove the key to let any branch deploy"
    )
    assert github.requests == []
