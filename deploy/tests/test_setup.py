"""`setup.py`, with a fake GitHub, `mise`, `gh` and `op`, and real throwaway keys."""

import json
import os
import subprocess
import sys
import tomllib
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import release_conventions as conventions
import setup as setup_script
from test_deploy import TASKS, repo, write  # noqa: F401 (repo is a fixture)

import deploy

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
        # The GitHub environments that have an FNOX_AGE_KEY secret.
        self.age_keys: set[str] = set()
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
        if rest == "secrets/FNOX_AGE_KEY":
            assert method == "GET"
            return {"name": "FNOX_AGE_KEY"} if name in self.age_keys else None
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
    monkeypatch.setattr(setup_script, "api", fake)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPOSITORY)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    bin = tmp_path / "bin"
    bin.mkdir()
    recorder(
        bin / "gh", tmp_path / "gh.log", 'if args == ["auth", "token"]: print("gh-login-token")'
    )
    recorder(bin / "op", tmp_path / "op.log")
    script(bin / "mise", '{ echo "$*"; env | grep "^DEPLOY_" | sort; } >> "$MISE_LOG"')
    monkeypatch.setenv("MISE_LOG", str(tmp_path / "mise.log"))
    monkeypatch.setenv("DEPLOY_OP_VAULT", "Lab Vault")
    monkeypatch.setenv("PATH", f"{bin}{os.pathsep}{os.environ['PATH']}")
    return fake


def script(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def recorder(path: Path, log: Path, then: str = "") -> None:
    """A command that appends its arguments and standard input to `log`,
    as a JSON line, then runs the Python in `then`."""
    path.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "args = sys.argv[1:]\n"
        "stdin = '' if args == ['auth', 'token'] else sys.stdin.read()\n"
        f"with open({str(log)!r}, 'a') as log:\n"
        "    log.write(json.dumps({'args': args, 'stdin': stdin}) + '\\n')\n"
        f"{then}\n"
    )
    path.chmod(0o755)


def calls(log: Path) -> list[dict[str, Any]]:
    """What a recorder logged, but `gh auth token`."""
    lines = log.read_text().splitlines() if log.exists() else []
    return [c for c in map(json.loads, lines) if c["args"] != ["auth", "token"]]


def setup(monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    """Run `mise run //deploy:setup -- <args>`, as mise hands them to setup.py."""
    positional = [arg for arg in args if arg != "--new-keys"]
    new_keys = "true" if "--new-keys" in args else "false"
    monkeypatch.setattr("sys.argv", ["setup.py", *positional, new_keys])
    setup_script.main()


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
    monkeypatch.setattr(conventions, "task_names", lambda: TASKS | {"//apps/shop:setup"})

    with pytest.raises(SystemExit) as exit:
        setup(monkeypatch, "staging", "shop")

    assert exit.value.code == 0

    deployment = Path.cwd().resolve() / "environments/staging/shop"
    assert (tmp_path / "mise.log").read_text().splitlines() == [
        "run //apps/shop:setup",
        f"DEPLOY_DEPLOYMENT_DIR={deployment}",
        "DEPLOY_ENVIRONMENT=staging",
        f"DEPLOY_FNOX_CONFIG={Path.cwd() / 'environments/staging/shop/fnox.toml'}",
        "DEPLOY_GITHUB_ENVIRONMENT=shop-staging",
        "DEPLOY_OP_VAULT=Lab Vault",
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


# --- FNOX_AGE_KEY -----------------------------------------------------------

SECRETS_FILE = Path("environments/staging/shop/fnox.toml")


def public_key(private: str) -> str:
    return subprocess.run(
        ["age-keygen", "-y"], input=private, capture_output=True, text=True, check=True
    ).stdout.strip()


def start_of(public: str) -> str:
    """The first 12 characters of a post-quantum public key after age1pq1."""
    return public.removeprefix("age1pq1")[:12]


def recipients() -> dict[str, list[str]]:
    profiles = tomllib.loads(SECRETS_FILE.read_text())["profiles"]
    return {name: profile["providers"]["age"]["recipients"] for name, profile in profiles.items()}


def setup_shop(monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    """Set up the shop in staging, with a `setup` task of its own."""
    monkeypatch.setattr(conventions, "task_names", lambda: TASKS | {"//apps/shop:setup"})
    with pytest.raises(SystemExit) as exit:
        setup(monkeypatch, "staging", "shop", *args)
    assert exit.value.code == 0


def test_setup_makes_a_key_pair_for_each_github_environment(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_shop(monkeypatch)

    secrets = {}
    for call in calls(tmp_path / "gh.log"):
        args = call["args"]
        assert args[:3] == ["secret", "set", "FNOX_AGE_KEY"]
        assert args[args.index("--repo") + 1] == REPOSITORY
        secrets[args[args.index("--env") + 1]] = call["stdin"]
    assert secrets.keys() == {"shop-staging", "shop-staging-preview"}
    # Only the key itself, without age-keygen's comment lines.
    assert all(
        key.startswith("AGE-SECRET-KEY-PQ-1") and len(key.splitlines()) == 1
        for key in secrets.values()
    )
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    saved = {}
    for call in calls(tmp_path / "op.log"):
        assert call["args"] == ["item", "create", "--vault", "Lab Vault", "-"]
        item = json.loads(call["stdin"])
        saved[item["title"]] = item["fields"][0]["value"]
        assert "whose public key matches" in item["fields"][1]["value"]
    # Dated and named by the public key, so no two items share a title.
    assert saved == {
        f"{REPOSITORY} {name} FNOX_AGE_KEY {today} {start_of(public_key(key))}": key
        for name, key in secrets.items()
    }
    # Only the public halves are in the file, each in its own profile.
    assert recipients() == {
        "deploy": [public_key(secrets["shop-staging"])],
        "preview": [public_key(secrets["shop-staging-preview"])],
    }
    assert "AGE-SECRET-KEY" not in SECRETS_FILE.read_text()
    assert deploy.secrets_file_problems(SECRETS_FILE.read_text(), "shop", True) == []


def test_setup_keeps_private_keys_out_of_arguments_and_output(
    github: FakeGitHub,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    setup_shop(monkeypatch)

    printed = capfd.readouterr()
    assert "AGE-SECRET-KEY" not in printed.out + printed.err
    for log in ("gh.log", "op.log"):
        for call in calls(tmp_path / log):
            assert not [arg for arg in call["args"] if "AGE-SECRET-KEY" in arg]
    assert "AGE-SECRET-KEY" not in (tmp_path / "mise.log").read_text()


def test_setup_keeps_a_key_the_file_and_github_both_have(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_shop(monkeypatch)
    text = (
        SECRETS_FILE.read_text()
        + '\n[profiles.deploy.secrets]\nTOKEN = { provider = "age", value = "x" }\n'
    )
    SECRETS_FILE.write_text(text)
    github.age_keys |= {"shop-staging", "shop-staging-preview"}
    (tmp_path / "gh.log").unlink()
    (tmp_path / "op.log").unlink()

    setup_shop(monkeypatch)

    assert calls(tmp_path / "gh.log") == []
    assert calls(tmp_path / "op.log") == []
    assert SECRETS_FILE.read_text() == text


def test_setup_replaces_a_key_github_lost_and_drops_its_secrets(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_shop(monkeypatch)
    before = recipients()
    SECRETS_FILE.write_text(
        SECRETS_FILE.read_text()
        + '\n[profiles.deploy.secrets]\nTOKEN = { provider = "age", value = "old" }\n'
        + '\n[profiles.preview.secrets]\nTOKEN = { provider = "age", value = "kept" }\n'
    )
    github.age_keys |= {"shop-staging-preview"}
    (tmp_path / "gh.log").unlink()

    setup_shop(monkeypatch)

    [call] = calls(tmp_path / "gh.log")
    assert call["args"][call["args"].index("--env") + 1] == "shop-staging"
    after = recipients()
    assert after["deploy"] == [public_key(call["stdin"])] != before["deploy"]
    assert after["preview"] == before["preview"]
    profiles = tomllib.loads(SECRETS_FILE.read_text())["profiles"]
    assert "secrets" not in profiles["deploy"]
    assert profiles["preview"]["secrets"] == {"TOKEN": {"provider": "age", "value": "kept"}}


def test_setup_needs_a_vault_before_it_makes_a_key(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEPLOY_OP_VAULT")
    monkeypatch.setattr(conventions, "task_names", lambda: TASKS | {"//apps/shop:setup"})

    with pytest.raises(SystemExit) as exit:
        setup(monkeypatch, "staging", "shop")

    assert exit.value.code == (
        "set DEPLOY_OP_VAULT to the 1Password vault for the new FNOX_AGE_KEY of"
        " shop-staging and shop-staging-preview"
    )
    assert github.writes() == []
    assert not SECRETS_FILE.exists()


def test_setup_fails_clearly_when_1password_does(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder(tmp_path / "bin" / "op", tmp_path / "op.log", "sys.exit(1)")
    monkeypatch.setattr(conventions, "task_names", lambda: TASKS | {"//apps/shop:setup"})

    with pytest.raises(SystemExit) as exit:
        setup(monkeypatch, "staging", "shop")

    assert str(exit.value.code).startswith("couldn't save owner/lab shop-staging FNOX_AGE_KEY ")
    assert "in 1Password vault Lab Vault" in str(exit.value.code)
    assert calls(tmp_path / "gh.log") == []
    assert not SECRETS_FILE.exists()


def test_an_app_without_a_setup_task_gets_no_key(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEPLOY_OP_VAULT")

    setup(monkeypatch, "production", "site")

    assert calls(tmp_path / "op.log") == []
    assert calls(tmp_path / "gh.log") == []
    assert not Path("environments/production/site/fnox.toml").exists()


def test_new_keys_replaces_keys_the_file_and_github_both_have(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_shop(monkeypatch)
    before = recipients()
    SECRETS_FILE.write_text(
        SECRETS_FILE.read_text()
        + '\n[profiles.deploy.secrets]\nTOKEN = { provider = "age", value = "old" }\n'
    )
    github.age_keys |= {"shop-staging", "shop-staging-preview"}
    (tmp_path / "gh.log").unlink()

    setup_shop(monkeypatch, "--new-keys")

    stored = {
        c["args"][c["args"].index("--env") + 1]: c["stdin"] for c in calls(tmp_path / "gh.log")
    }
    assert recipients() == {
        "deploy": [public_key(stored["shop-staging"])],
        "preview": [public_key(stored["shop-staging-preview"])],
    }
    assert not set(before["deploy"] + before["preview"]) & set(
        recipients()["deploy"] + recipients()["preview"]
    )
    assert "secrets" not in tomllib.loads(SECRETS_FILE.read_text())["profiles"]["deploy"]


EMPTY_VALUE = '\n[profiles.deploy.secrets]\nTOKEN = { provider = "age", value = "" }\n'


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('recipients = ["age1pq1', 'recipients = ["age1classic'),
        ("\n[profiles.preview", EMPTY_VALUE + "\n[profiles.preview"),
        ("\n[profiles.preview", '\n[profiles.deploy.env]\nX = "1"\n\n[profiles.preview'),
    ],
)
def test_new_keys_replaces_a_secrets_file_of_the_wrong_shape(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, old: str, new: str
) -> None:
    setup_shop(monkeypatch)
    text = SECRETS_FILE.read_text().replace(old, new, 1)
    SECRETS_FILE.write_text(text)
    assert deploy.secrets_file_problems(text, "shop", True) != []
    github.age_keys |= {"shop-staging", "shop-staging-preview"}

    setup_shop(monkeypatch, "--new-keys")

    assert deploy.secrets_file_problems(SECRETS_FILE.read_text(), "shop", True) == []


def test_new_keys_needs_a_secrets_file_of_profile_tables(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(str(SECRETS_FILE), '[profiles]\ndeploy = "x"\n')
    monkeypatch.setattr(conventions, "task_names", lambda: TASKS | {"//apps/shop:setup"})

    with pytest.raises(SystemExit) as exit:
        setup(monkeypatch, "staging", "shop", "--new-keys")

    assert str(exit.value.code).endswith(
        "environments/staging/shop/fnox.toml isn't TOML with a table for each profile,"
        " so setup can't replace it"
    )
    assert github.writes() == []
    assert SECRETS_FILE.read_text() == '[profiles]\ndeploy = "x"\n'


def test_setup_keeps_a_description_s_non_ascii_text(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_shop(monkeypatch)
    description = "Clé \U0001f511 and\ttab \x7f"
    SECRETS_FILE.write_text(
        SECRETS_FILE.read_text()
        + '\n[profiles.preview.secrets]\nTOKEN = { provider = "age", value = "kept",'
        + ' description = "Clé \U0001f511 and\\ttab \\u007f" }\n'
    )
    github.age_keys |= {"shop-staging-preview"}

    setup_shop(monkeypatch)

    text = SECRETS_FILE.read_text()
    assert "Clé \U0001f511" in text
    secret = tomllib.loads(text)["profiles"]["preview"]["secrets"]["TOKEN"]
    assert secret["description"] == description
    assert deploy.secrets_file_problems(text, "shop", True) == []


@pytest.mark.parametrize(
    "text",
    [
        "[profiles\n",
        "profiles = 1\n",
        '[profiles]\ndeploy = "x"\n',
        "[profiles.deploy]\nproviders = 1\n",
        # Not a bare key, which setup would write as one.
        '[profiles.deploy.secrets]\n"A TOKEN" = { provider = "age", value = "x" }\n',
    ],
)
def test_setup_fails_clearly_on_a_secrets_file_of_the_wrong_shape(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    write(str(SECRETS_FILE), text)
    monkeypatch.setattr(conventions, "task_names", lambda: TASKS | {"//apps/shop:setup"})

    with pytest.raises(SystemExit) as exit:
        setup(monkeypatch, "staging", "shop")

    assert str(exit.value.code).endswith(
        "environments/staging/shop/fnox.toml isn't a valid secrets file;"
        " run `mise run //deploy:check`"
    )
    assert github.writes() == []
    assert calls(tmp_path / "op.log") == []
    assert SECRETS_FILE.read_text() == text
