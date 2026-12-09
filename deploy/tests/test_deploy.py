import base64
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

import deploy
import release

# Every app task in the throwaway repository: `shop` deploys with Pulumi,
# `site` is a Pages app, and `tool` has no deploy tasks. The tests stand in
# for `mise tasks` with these; the apps' mise configs (CONFIGS) hold the
# same tasks, for the check that reads a release's tasks at its tag.
TASKS = {
    "//apps/shop:test",
    "//apps/shop:preview",
    "//apps/shop:deploy",
    "//apps/site:pages",
    "//apps/tool:test",
}
CONFIGS = {
    app: "".join(f'[tasks.{name}]\nrun = "true"\n' for name in names)
    for app, names in {
        "shop": ("test", "preview", "deploy"),
        "site": ("pages",),
        "tool": ("test",),
    }.items()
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
    """A repository with the shop in both environments (see `valid`)."""
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setattr(release, "task_names", lambda: TASKS)
    git("init", "-q", "-b", "main")
    git("config", "user.name", "test")
    git("config", "user.email", "test@example.com")
    for app, config in CONFIGS.items():
        write(f"apps/{app}/file")
        write(f"apps/{app}/.config/mise.toml", config)
    write("environments/environments.toml", ENVIRONMENTS)
    deployment("staging", "shop", "1.1.0")
    deployment("production", "shop", "1.0.0")
    commit_all("chore: add the apps and environments")
    git("tag", "shop-v1.1.0")
    git("tag", "shop-1.0.0")  # the tag form from before tags took a `v`
    return root


@pytest.fixture
def valid(repo: Path) -> Path:
    """`repo` with the site in production too, so every deployable app has a
    Deployment and `check` passes."""
    deployment("production", "site", "1.0.0", stack=False)
    git("tag", "site-v1.0.0")
    return repo


def check(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> list[str]:
    """Run `deploy.py check`; the problems it prints, none when it passes."""
    monkeypatch.setattr("sys.argv", ["deploy.py", "check"])
    with pytest.raises(SystemExit) as exit:
        deploy.main()
    problems = capsys.readouterr().err.splitlines()
    assert exit.value.code == (1 if problems else 0)
    return problems


def test_a_valid_tree_passes(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check(monkeypatch, capsys) == []


def test_an_environment_not_in_order_fails(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    deployment("qa", "shop", "1.1.0")

    assert check(monkeypatch, capsys) == [
        "environments/qa/shop: environment qa isn't in environments.toml's order"
    ]


def test_a_directory_for_something_that_isn_t_an_app_fails(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    deployment("staging", "shpo", "1.1.0")

    assert check(monkeypatch, capsys) == ["environments/staging/shpo: shpo isn't an app"]


def test_an_app_that_isn_t_deployable_fails(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    deployment("staging", "tool", "1.0.0")
    git("tag", "tool-v1.0.0")

    assert check(monkeypatch, capsys) == [
        "environments/staging/tool: tool isn't deployable"
        " (it needs `preview` and `deploy` tasks, or a `pages` task)"
    ]


def test_a_pulumi_app_without_its_stack_config_fails(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    Path("environments/production/shop/Pulumi.production.yaml").unlink()

    assert check(monkeypatch, capsys) == [
        "environments/production/shop: Pulumi.production.yaml is missing"
    ]


def test_a_version_with_no_release_tag_fails(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    deployment("staging", "shop", "1.2.0")

    assert check(monkeypatch, capsys) == [
        "environments/staging/shop: shop 1.2.0 has no release tag (shop-v1.2.0)"
    ]


def origin_with_tag(repo: Path, tmp_path: Path, tag: str) -> None:
    """Give the repository an origin, a bare clone with `tag` added."""
    origin = tmp_path / "origin.git"
    git("clone", "-q", "--bare", str(repo), str(origin))
    git("-C", str(origin), "tag", tag, "main")
    git("remote", "add", "origin", str(origin))


def test_local_tags_need_no_origin(
    valid: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Every pin's tag is local, so the check never reads the origin.
    git("remote", "add", "origin", str(tmp_path / "nowhere.git"))

    assert check(monkeypatch, capsys) == []


def test_an_unreachable_origin_is_reported(
    valid: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    git("remote", "add", "origin", str(tmp_path / "nowhere.git"))
    deployment("staging", "shop", "1.2.0")

    [line] = check(monkeypatch, capsys)
    assert line.startswith("couldn't read origin's tags: fatal: ")


def test_a_tag_only_the_origin_has_counts(
    valid: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # CI's test jobs check out one commit, without tags.
    origin_with_tag(valid, tmp_path, "shop-v1.2.0")
    deployment("staging", "shop", "1.2.0")

    assert check(monkeypatch, capsys) == []


def test_a_legacy_tag_only_the_origin_has_counts(
    valid: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    origin_with_tag(valid, tmp_path, "shop-1.2.0")
    deployment("staging", "shop", "1.2.0")

    assert check(monkeypatch, capsys) == []


def test_a_deployment_without_deployment_toml_fails(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    Path("environments/staging/shop/deployment.toml").unlink()

    assert check(monkeypatch, capsys) == ["environments/staging/shop: deployment.toml is missing"]


def test_a_deployment_without_a_version_passes(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Set up, with nothing deployed yet: the first Deploy pull request pins it.
    write("environments/staging/shop/deployment.toml", "# No release yet.\nauto_merge = false\n")

    assert check(monkeypatch, capsys) == []


def release_without_deploy_tasks(app: str, version: str) -> None:
    """Tag `app`'s release `version` on a commit where the app has only a
    `test` task, as a release from before it could deploy, then restore its
    tasks on main."""
    config = Path(f"apps/{app}/.config/mise.toml")
    tasks = config.read_text()
    config.write_text(CONFIGS["tool"])
    commit_all(f"chore(release): {app} v{version}")
    git("tag", f"{app}-v{version}")
    config.write_text(tasks)
    commit_all(f"feat({app}): deploy it")


def test_a_release_without_deploy_tasks_fails(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    release_without_deploy_tasks("shop", "0.9.0")
    release_without_deploy_tasks("site", "0.9.0")
    deployment("staging", "shop", "0.9.0")
    deployment("production", "site", "0.9.0", stack=False)

    assert check(monkeypatch, capsys) == [
        f"environments/{where}: {app} 0.9.0's release has no deploy tasks (preview and"
        " deploy, or pages): pin a newer release, or leave version out until one exists"
        for where, app in (("production/site", "site"), ("staging/shop", "shop"))
    ]


def test_a_release_s_file_tasks_count(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # mise also finds tasks as executable files in a task directory, named
    # without a script extension, and a directory's `_default` as the directory.
    write("apps/shop/.config/mise.toml", CONFIGS["tool"])
    write("apps/shop/mise-tasks/preview.sh", "#!/bin/sh\n")
    write("apps/shop/.mise/tasks/deploy/_default", "#!/bin/sh\n")
    for task in ("mise-tasks/preview.sh", ".mise/tasks/deploy/_default"):
        Path("apps/shop", task).chmod(0o755)
    commit_all("chore(release): shop v1.2.0")
    git("tag", "shop-v1.2.0")
    deployment("staging", "shop", "1.2.0")

    assert check(monkeypatch, capsys) == []


def test_a_release_s_toml_task_file_counts(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A .toml file in a task directory holds tasks as its top-level keys.
    write("apps/shop/.config/mise.toml", CONFIGS["tool"])
    write("apps/shop/mise-tasks/deploy.toml", 'preview = "true"\n\n[deploy]\nrun = "true"\n')
    commit_all("chore(release): shop v1.2.0")
    git("tag", "shop-v1.2.0")
    deployment("staging", "shop", "1.2.0")

    assert check(monkeypatch, capsys) == []


@pytest.mark.parametrize(
    ("task", "text"),
    [
        ("mise-tasks/deploy", "#!/bin/sh\n"),  # not executable, so not a task
        # mise skips names starting with `.`
        ("mise-tasks/.hidden/more.toml", 'deploy = "true"\n'),
        ("mise-tasks/.more.toml", 'deploy = "true"\n'),
    ],
)
def test_a_release_s_file_that_mise_skips_doesn_t_count(
    task: str,
    text: str,
    valid: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write("apps/shop/.config/mise.toml", CONFIGS["tool"] + '[tasks.preview]\nrun = "true"\n')
    write(f"apps/shop/{task}", text)
    commit_all("chore(release): shop v1.2.0")
    git("tag", "shop-v1.2.0")
    deployment("staging", "shop", "1.2.0")

    assert check(monkeypatch, capsys) == [
        "environments/staging/shop: shop 1.2.0's release has no deploy tasks (preview and"
        " deploy, or pages): pin a newer release, or leave version out until one exists"
    ]


def ci_clone(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shallow: bool) -> None:
    """Push `repo`, tags and all, to a bare origin, and move into a clone of
    its main without tags, as CI's test jobs check out: one commit deep
    when `shallow`."""
    origin = tmp_path / "origin.git"
    git("clone", "-q", "--bare", str(repo), str(origin))
    clone = tmp_path / "clone"
    depth = ["--depth", "1"] if shallow else []
    git("clone", "-q", "--no-tags", *depth, f"file://{origin}", str(clone))
    monkeypatch.chdir(clone)


def test_a_release_without_deploy_tasks_fails_in_a_shallow_clone_without_tags(
    valid: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    release_without_deploy_tasks("shop", "0.9.0")
    deployment("staging", "shop", "0.9.0")
    commit_all("chore(deploy): shop v0.9.0 to staging")
    ci_clone(valid, tmp_path, monkeypatch, shallow=True)
    calls = Calls(monkeypatch)

    assert check(monkeypatch, capsys) == [
        "environments/staging/shop: shop 0.9.0's release has no deploy tasks (preview and"
        " deploy, or pages): pin a newer release, or leave version out until one exists"
    ]
    # Every pin's tag in one fetch, one commit deep, so the clone stays shallow.
    [fetch] = [args for args, _ in calls.calls if args[:2] == ("git", "fetch")]
    assert "--depth" in fetch
    assert {arg for arg in fetch if arg.startswith("+refs/tags/")} == {
        f"+refs/tags/{tag}:refs/tags/{tag}" for tag in ("shop-v0.9.0", "shop-1.0.0", "site-v1.0.0")
    }
    assert git("rev-parse", "--is-shallow-repository") == "true\n"


def test_a_full_clone_without_tags_stays_full(
    valid: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    commit_all("chore: add the site's Deployment")
    ci_clone(valid, tmp_path, monkeypatch, shallow=False)
    calls = Calls(monkeypatch)

    assert check(monkeypatch, capsys) == []
    [fetch] = [args for args, _ in calls.calls if args[:2] == ("git", "fetch")]
    assert "--depth" not in fetch
    assert git("rev-parse", "--is-shallow-repository") == "false\n"


def test_a_release_tag_that_can_t_be_fetched_is_reported(
    valid: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    commit_all("chore: add the site's Deployment")
    ci_clone(valid, tmp_path, monkeypatch, shallow=True)
    real = release.run

    def run(*args: str, env: dict[str, str] | None = None) -> str:
        if args[:2] == ("git", "fetch"):
            raise subprocess.CalledProcessError(128, args, "", "fatal: the remote hung up\n")
        return real(*args, env=env)

    monkeypatch.setattr(release, "run", run)

    assert check(monkeypatch, capsys) == [
        f"environments/{where}: couldn't fetch {tag} from origin: fatal: the remote hung up"
        for where, tag in (
            ("production/shop", "shop-1.0.0"),
            ("production/site", "site-v1.0.0"),
            ("staging/shop", "shop-v1.1.0"),
        )
    ]


def test_a_deployable_app_with_no_deployment_fails(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for environment in ("staging", "production"):
        for file in Path(f"environments/{environment}/shop").iterdir():
            file.unlink()
        Path(f"environments/{environment}/shop").rmdir()

    assert check(monkeypatch, capsys) == [
        "apps/shop: shop has `preview` and `deploy` tasks but no Deployment in environments/"
    ]


def test_a_pages_app_with_no_deployment_fails(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for file in Path("environments/production/site").iterdir():
        file.unlink()
    Path("environments/production/site").rmdir()

    assert check(monkeypatch, capsys) == [
        "apps/site: site has a `pages` task but no Deployment in environments/"
    ]


def test_every_problem_is_reported(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    deployment("qa", "shop", "1.1.0")
    deployment("staging", "shpo", "1.1.0")

    assert check(monkeypatch, capsys) == [
        "environments/qa/shop: environment qa isn't in environments.toml's order",
        "environments/staging/shpo: shpo isn't an app",
    ]


def test_an_unknown_command_fails(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["deploy.py", "undeploy"])
    with pytest.raises(SystemExit) as exit:
        deploy.main()

    assert exit.value.code == 2
    assert "invalid choice: 'undeploy'" in capsys.readouterr().err


def test_deployments_hold_their_settings(repo: Path) -> None:
    write(
        "environments/staging/shop/deployment.toml",
        'version = "1.1.0"\nauto_merge = false\n',
    )

    assert deploy.deployments() == [
        deploy.Deployment("shop", "production", {"version": "1.0.0"}),
        deploy.Deployment("shop", "staging", {"version": "1.1.0", "auto_merge": False}),
    ]


def test_deployments_read_from_a_git_ref(repo: Path) -> None:
    git("tag", "before")
    deployment("staging", "shop", "1.2.0")
    deployment("staging", "site", "2.0.0", stack=False)
    commit_all("chore: bump the shop and add the site")
    deployment("production", "shop", "1.1.0")  # not committed

    assert deploy.deployments("before") == [
        deploy.Deployment("shop", "production", {"version": "1.0.0"}),
        deploy.Deployment("shop", "staging", {"version": "1.1.0"}),
    ]
    assert deploy.deployments("HEAD") == [
        deploy.Deployment("shop", "production", {"version": "1.0.0"}),
        deploy.Deployment("shop", "staging", {"version": "1.2.0"}),
        deploy.Deployment("site", "staging", {"version": "2.0.0"}),
    ]


def test_auto_merge_takes_the_environment_default(repo: Path) -> None:
    config = deploy.environments()
    staging, production = (
        deploy.Deployment("shop", environment, {"version": "1.0.0"})
        for environment in ("staging", "production")
    )

    assert deploy.auto_merge(staging, config) is True
    assert deploy.auto_merge(production, config) is False


def test_a_deployment_can_override_auto_merge(repo: Path) -> None:
    config = deploy.environments()
    staging = deploy.Deployment("shop", "staging", {"version": "1.0.0", "auto_merge": False})
    production = deploy.Deployment("shop", "production", {"version": "1.0.0", "auto_merge": True})

    assert deploy.auto_merge(staging, config) is False
    assert deploy.auto_merge(production, config) is True


def test_a_deployment_describes_how_it_deploys(repo: Path) -> None:
    apps = release.find_apps()
    tags = {"shop-v1.1.0", "shop-1.0.0", "site-v2.0.0"}
    shop = deploy.Deployment("shop", "production", {"version": "1.0.0"})
    site = deploy.Deployment("site", "staging", {"version": "2.0.0"})

    assert deploy.describe(shop, apps, TASKS, tags) == {
        "app": "shop",
        "environment": "production",
        "version": "1.0.0",
        "tag": "shop-1.0.0",
        "kind": "pulumi",
        "root": "apps/shop",
    }
    assert deploy.describe(site, apps, TASKS, tags) == {
        "app": "site",
        "environment": "staging",
        "version": "2.0.0",
        "tag": "site-v2.0.0",
        "kind": "pages",
        "root": "apps/site",
    }


# A Deployment's secrets file, as `//deploy:setup` writes it: placeholders
# stand in for the post-quantum recipients and ciphertexts.
RECIPIENT = "age1pq1" + "q" * 40
SECRETS_FILE = f"""\
[profiles.deploy.providers.age]
type = "age"
recipients = ["{RECIPIENT}"]

[profiles.deploy.secrets]
CLOUDFLARE_API_TOKEN = {{ provider = "age", value = "ciphertext" }}

[profiles.preview.providers.age]
type = "age"
recipients = ["{RECIPIENT}"]
"""


def secrets_file(text: str, where: str = "environments/staging/shop") -> None:
    write(f"{where}/fnox.toml", text)


def test_a_valid_secrets_file_passes(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secrets_file(SECRETS_FILE)

    assert check(monkeypatch, capsys) == []


def test_a_secrets_file_that_isn_t_toml_fails(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secrets_file("[profiles.deploy\n")

    [problem] = check(monkeypatch, capsys)
    assert problem.startswith("environments/staging/shop: fnox.toml isn't valid TOML: ")


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (
            '[secrets]\nTOKEN = { default = "plain" }\n',
            "fnox.toml has `secrets` at the top level: only profiles `deploy` and"
            " `preview` may hold anything",
        ),
        (
            SECRETS_FILE.replace("profiles.preview.", "profiles.staging."),
            "fnox.toml has profile `staging`: only `deploy` and `preview` are allowed",
        ),
        (
            SECRETS_FILE + '\n[profiles.deploy.env]\nX = "1"\n',
            "fnox.toml's profile `deploy` has `env`: only `providers` and `secrets` are allowed",
        ),
        (
            SECRETS_FILE.replace('type = "age"', 'type = "1password"', 1),
            "fnox.toml's profile `deploy` has provider `age` of type `1password`:"
            " only age providers are allowed",
        ),
        (
            SECRETS_FILE.replace(f'["{RECIPIENT}"]', '["age1classic"]', 1),
            "fnox.toml's profile `deploy` provider `age` needs exactly one"
            " post-quantum recipient (age1pq1…)",
        ),
        (
            SECRETS_FILE.replace('provider = "age"', 'provider = "op"'),
            "fnox.toml's profile `deploy` secret `CLOUDFLARE_API_TOKEN` needs an age"
            " provider of its profile and an encrypted `value`",
        ),
        (
            SECRETS_FILE.replace(', value = "ciphertext"', ', default = "plain"'),
            "fnox.toml's profile `deploy` secret `CLOUDFLARE_API_TOKEN` needs an age"
            " provider of its profile and an encrypted `value`",
        ),
    ],
)
def test_a_secrets_file_with_more_than_age_encrypted_profiles_fails(
    valid: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    text: str,
    problem: str,
) -> None:
    secrets_file(text)

    assert check(monkeypatch, capsys) == [f"environments/staging/shop: {problem}"]


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("profiles = 1\n", "fnox.toml's `profiles` must be a table"),
        ('[profiles]\ndeploy = "x"\n', "fnox.toml's profile `deploy` must be a table"),
        (
            '[profiles.deploy]\nproviders = "x"\n',
            "fnox.toml's profile `deploy` `providers` must be a table",
        ),
        (
            '[profiles.deploy.providers]\nage = "x"\n',
            "fnox.toml's profile `deploy` provider `age` must be a table",
        ),
        (
            '[profiles.deploy]\nsecrets = "x"\n',
            "fnox.toml's profile `deploy` `secrets` must be a table",
        ),
    ],
)
def test_a_secrets_file_of_the_wrong_shape_fails_without_a_traceback(
    valid: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    text: str,
    problem: str,
) -> None:
    secrets_file(text)

    assert check(monkeypatch, capsys) == [f"environments/staging/shop: {problem}"]


@pytest.mark.parametrize(
    "name", ["cloudflare_api_token", "Token", "1TOKEN", "API-KEY", "PATH", "DEPLOY_X", "FNOX_X"]
)
def test_a_secret_needs_an_upper_snake_case_name_the_tooling_doesn_t_use(
    valid: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    secrets_file(SECRETS_FILE.replace("CLOUDFLARE_API_TOKEN", f'"{name}"'))

    assert check(monkeypatch, capsys) == [
        f"environments/staging/shop: fnox.toml's profile `deploy` secret `{name}` needs an"
        " upper snake case name that isn't PATH and doesn't start with DEPLOY_ or FNOX_"
    ]


def test_a_preview_profile_needs_an_app_that_previews(
    valid: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secrets_file(SECRETS_FILE, "environments/production/site")

    assert check(monkeypatch, capsys) == [
        "environments/production/site: fnox.toml has profile `preview`, but site has no"
        " `preview` task, so no preview GitHub environment"
    ]


def outputs(path: Path) -> dict[str, object]:
    """The GITHUB_OUTPUT file's values, each decoded from JSON."""
    lines = path.read_text().splitlines() if path.exists() else []
    return {key: json.loads(value) for key, _, value in (line.partition("=") for line in lines)}


@pytest.fixture
def output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The file a command writes its GITHUB_OUTPUT to."""
    path = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(path))
    return path


def cli(monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    monkeypatch.setattr("sys.argv", ["deploy.py", *args])
    deploy.main()


def bump(environment: str, app: str, version: str) -> str:
    """Commit a new pin for the Deployment; the commit's ID."""
    write(f"environments/{environment}/{app}/deployment.toml", f'version = "{version}"\n')
    commit_all(f"chore(deploy): {app} v{version} to {environment}")
    return git("rev-parse", "HEAD").strip()


def shop(environment: str, version: str, tag: str | None) -> dict[str, str | None]:
    return {
        "app": "shop",
        "environment": environment,
        "version": version,
        "tag": tag,
        "kind": "pulumi",
        "root": "apps/shop",
    }


def test_changed_lists_a_bumped_deployment(
    repo: Path, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git("tag", "shop-v1.2.0")
    after = bump("staging", "shop", "1.2.0")

    cli(monkeypatch, "changed", "main~1", after)

    assert outputs(output) == {"deployments": [shop("staging", "1.2.0", "shop-v1.2.0")]}


def test_changed_counts_a_reverted_pin(
    repo: Path, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = bump("staging", "shop", "1.2.0")
    bump("staging", "shop", "1.1.0")

    cli(monkeypatch, "changed", before, "HEAD")

    assert outputs(output) == {"deployments": [shop("staging", "1.1.0", "shop-v1.1.0")]}


def test_changed_lists_several_deployments(
    repo: Path, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git("tag", "site-v2.0.0")
    git("tag", "before")
    write("environments/production/shop/deployment.toml", 'version = "1.1.0"\n')
    deployment("staging", "site", "2.0.0", stack=False)
    commit_all("chore(deploy): promote the shop and add the site")

    cli(monkeypatch, "changed", "before", "HEAD")

    assert outputs(output) == {
        "deployments": [
            shop("production", "1.1.0", "shop-v1.1.0"),
            {
                "app": "site",
                "environment": "staging",
                "version": "2.0.0",
                "tag": "site-v2.0.0",
                "kind": "pages",
                "root": "apps/site",
            },
        ]
    }


def test_changed_ignores_changes_that_aren_t_pins(
    repo: Path, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git("tag", "before")
    write("apps/shop/file", "changed\n")
    write("environments/staging/shop/Pulumi.staging.yaml", "config: {shop:debug: true}\n")
    write(
        "environments/staging/shop/deployment.toml",
        '# a comment\nversion = "1.1.0"\nauto_merge = false\n',
    )
    commit_all("feat(shop): change the shop and its settings")

    cli(monkeypatch, "changed", "before", "HEAD")

    assert outputs(output) == {"deployments": []}


def test_list_lists_every_deployment(
    repo: Path, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git("tag", "site-v2.0.0")
    deployment("staging", "site", "2.0.0", stack=False)

    cli(monkeypatch, "list")

    assert outputs(output) == {
        "deployments": [
            shop("production", "1.0.0", "shop-1.0.0"),
            shop("staging", "1.1.0", "shop-v1.1.0"),
            {
                "app": "site",
                "environment": "staging",
                "version": "2.0.0",
                "tag": "site-v2.0.0",
                "kind": "pages",
                "root": "apps/site",
            },
        ]
    }


def test_list_takes_only_apps_with_a_task(
    repo: Path, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(release, "task_names", lambda: TASKS | {"//apps/shop:drift"})
    deployment("staging", "site", "2.0.0", stack=False)

    cli(monkeypatch, "list", "--task", "drift")

    assert outputs(output) == {
        "deployments": [
            shop("production", "1.0.0", "shop-1.0.0"),
            shop("staging", "1.1.0", "shop-v1.1.0"),
        ]
    }


def unpin(environment: str, app: str) -> None:
    """Leave the Deployment set up with no release pinned."""
    write(f"environments/{environment}/{app}/deployment.toml", "# No release yet.\n")


def test_list_skips_an_unpinned_deployment(
    repo: Path, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(release, "task_names", lambda: TASKS | {"//apps/shop:drift"})
    unpin("production", "shop")

    cli(monkeypatch, "list")
    cli(monkeypatch, "list", "--task", "drift")

    # Nothing is deployed there to check for drift, or to deploy.
    assert outputs(output) == {"deployments": [shop("staging", "1.1.0", "shop-v1.1.0")]}


def test_changed_skips_an_unpinned_deployment(
    repo: Path, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git("tag", "before")
    unpin("staging", "site")
    commit_all("chore: set up the site in staging")

    cli(monkeypatch, "changed", "before", "HEAD")

    assert outputs(output) == {"deployments": []}


@pytest.fixture
def task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Stand in for `mise run`: the task records its name, directory and
    environment in the file returned, prints the secret LEAK when set, and
    fails when the secret FAIL is set."""
    record = tmp_path / "task.json"
    script = (
        "import json, os, sys\n"
        "record = {'task': sys.argv[1], 'cwd': os.getcwd(), 'env': dict(os.environ)}\n"
        f"json.dump(record, open({str(record)!r}, 'w'))\n"
        "print('ran', sys.argv[1])\n"
        "print('leaked', os.environ['LEAK']) if 'LEAK' in os.environ else None\n"
        "print('\\x1b[1mwarned\\x1b[0m', file=sys.stderr)\n"
        "sys.exit(3 if 'FAIL' in os.environ else 0)\n"
    )
    monkeypatch.setattr(
        deploy, "task_command", lambda root, name: [sys.executable, "-c", script, f"{root}:{name}"]
    )
    return record


def run_task(monkeypatch: pytest.MonkeyPatch, *args: str) -> int | str | None:
    monkeypatch.setattr("sys.argv", ["deploy.py", "run", *args])
    with pytest.raises(SystemExit) as exit:
        deploy.main()
    return exit.value.code


def test_run_names_the_environments(
    repo: Path, task: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert run_task(monkeypatch, "shop", "staging", "deploy") == 0

    ran = json.loads(task.read_text())
    assert ran["task"] == "apps/shop:deploy"
    assert ran["env"]["DEPLOY_ENVIRONMENT"] == "staging"
    assert ran["env"]["DEPLOY_GITHUB_ENVIRONMENT"] == "shop-staging"
    assert ran["env"]["DEPLOY_PREVIEW_GITHUB_ENVIRONMENT"] == "shop-staging-preview"
    assert ran["env"]["DEPLOY_DEPLOYMENT_DIR"] == str(repo.resolve() / "environments/staging/shop")
    assert ran["cwd"] == str(repo.resolve())


def test_run_fails_when_the_task_does(
    repo: Path, task: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAIL", "1")

    assert run_task(monkeypatch, "shop", "staging", "smoke") == 3


# --- Deployment secrets ----------------------------------------------------
# Real fnox and age (the test task's tools), with throwaway keys made here.


@dataclass
class Keys:
    """A throwaway age key pair for each profile of a secrets file."""

    directory: Path

    def private(self, profile: str) -> str:
        return (self.directory / f"{profile}.key").read_text()

    def public(self, profile: str) -> str:
        return subprocess.run(
            ["age-keygen", "-y", str(self.directory / f"{profile}.key")],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()


@pytest.fixture
def keys(tmp_path: Path) -> Keys:
    directory = tmp_path / "keys"
    directory.mkdir()
    for profile in deploy.PROFILES:
        subprocess.run(
            ["age-keygen", "-o", str(directory / f"{profile}.key")],
            check=True,
            capture_output=True,
        )
    return Keys(directory)


def encrypt(keys: Keys, secrets: dict[str, dict[str, str]], tmp_path: Path) -> Path:
    """Write the shop's staging secrets file, each profile's `secrets`
    encrypted to its own key, as setup does."""
    path = Path("environments/staging/shop/fnox.toml")
    path.write_text(
        "".join(
            f'[profiles.{profile}.providers.age]\ntype = "age"\n'
            f'recipients = ["{keys.public(profile)}"]\n\n'
            for profile in deploy.PROFILES
        )
    )
    empty = tmp_path / "fnox-config"
    empty.mkdir(exist_ok=True)
    for profile, values in secrets.items():
        for name, value in values.items():
            subprocess.run(
                ["fnox", "-c", str(path), "-P", profile, "set", name, "--provider", "age"],
                input=value,
                text=True,
                check=True,
                capture_output=True,
                env={**os.environ, "FNOX_CONFIG_DIR": str(empty)},
            )
    return path


def no_fnox(monkeypatch: pytest.MonkeyPatch) -> None:
    def decrypt(*args: object) -> None:
        raise AssertionError("fnox ran")

    monkeypatch.setattr(deploy, "decrypt", decrypt)


def test_run_without_a_secrets_file_adds_no_secrets(
    repo: Path, task: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As in a job whose GitHub environment has no FNOX_AGE_KEY, such as Pages.
    monkeypatch.setenv("FNOX_AGE_KEY", "")
    no_fnox(monkeypatch)

    assert run_task(monkeypatch, "shop", "staging", "deploy", "--secrets", "deploy") == 0

    assert "FNOX_AGE_KEY" not in json.loads(task.read_text())["env"]


def test_run_without_secrets_in_the_profile_needs_no_key(
    repo: Path, task: Path, keys: Keys, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    encrypt(keys, {"deploy": {"TOKEN": "deploy-token"}}, tmp_path)
    monkeypatch.delenv("FNOX_AGE_KEY", raising=False)
    no_fnox(monkeypatch)

    assert run_task(monkeypatch, "shop", "staging", "preview", "--secrets", "preview") == 0

    assert "TOKEN" not in json.loads(task.read_text())["env"]


@pytest.mark.parametrize(
    ("profile", "github_environment"),
    [("deploy", "shop-staging"), ("preview", "shop-staging-preview")],
)
def test_run_fails_clearly_when_its_secrets_have_no_key(
    repo: Path,
    task: Path,
    keys: Keys,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    profile: str,
    github_environment: str,
) -> None:
    encrypt(keys, {profile: {"TOKEN": "token"}}, tmp_path)
    monkeypatch.setenv("FNOX_AGE_KEY", "")

    code = run_task(monkeypatch, "shop", "staging", "deploy", "--secrets", profile)

    assert code == (
        f"{github_environment} has no FNOX_AGE_KEY; run `mise run //deploy:setup -- staging shop`"
    )
    assert not task.exists()


def test_run_decrypts_the_profile_s_secrets_into_the_task(
    repo: Path, task: Path, keys: Keys, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    encrypt(
        keys,
        {"deploy": {"TOKEN": "deploy-token", "OTHER": "x"}, "preview": {"TOKEN": "preview-token"}},
        tmp_path,
    )
    monkeypatch.setenv("FNOX_AGE_KEY", keys.private("deploy"))

    assert run_task(monkeypatch, "shop", "staging", "deploy", "--secrets", "deploy") == 0

    env = json.loads(task.read_text())["env"]
    assert env["TOKEN"] == "deploy-token"
    assert env["OTHER"] == "x"
    assert "FNOX_AGE_KEY" not in env


def test_run_with_the_preview_key_can_t_read_deploy_secrets(
    repo: Path, task: Path, keys: Keys, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    encrypt(keys, {"deploy": {"TOKEN": "deploy-token"}, "preview": {"TOKEN": "p"}}, tmp_path)
    monkeypatch.setenv("FNOX_AGE_KEY", keys.private("preview"))

    code = run_task(monkeypatch, "shop", "staging", "deploy", "--secrets", "deploy")

    assert str(code).startswith("couldn't decrypt ")
    assert "/environments/staging/shop/fnox.toml's deploy secrets:" in str(code)
    assert str(code).endswith(
        "\nif the key and the secrets file don't match, rerun"
        " `mise run //deploy:setup -- staging shop --new-keys` and merge its file change"
    )
    assert "deploy-token" not in str(code)
    assert not task.exists()


def test_run_masks_the_key_in_fnox_s_error_and_turns_off_colour(
    repo: Path,
    task: Path,
    keys: Keys,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    encrypt(keys, {"deploy": {"TOKEN": "deploy-token"}}, tmp_path)
    key = keys.private("deploy")
    monkeypatch.setenv("FNOX_AGE_KEY", key)
    # A fnox that fails, echoing the key it was given and NO_COLOR.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "fnox"
    fake.write_text(
        "#!/usr/bin/env python3\n"
        "import os, sys\n"
        "print('bad key:', os.environ['FNOX_AGE_KEY'], file=sys.stderr)\n"
        "print('NO_COLOR=' + os.environ.get('NO_COLOR', ''), file=sys.stderr)\n"
        "sys.exit(1)\n"
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    code = str(run_task(monkeypatch, "shop", "staging", "deploy", "--secrets", "deploy"))

    assert code.startswith("couldn't decrypt")
    assert "NO_COLOR=1" in code
    assert "bad key: ***" in code
    printed = capfd.readouterr()
    for line in key.splitlines():
        if line.strip():
            assert line not in code + printed.out + printed.err
    assert not task.exists()


@pytest.mark.parametrize(
    "text", ["profiles = 1\n", '[profiles]\ndeploy = "x"\n', "[profiles.deploy]\nsecrets = 1\n"]
)
def test_run_fails_clearly_on_a_secrets_file_of_the_wrong_shape(
    repo: Path, task: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    secrets_file(text)
    no_fnox(monkeypatch)

    code = run_task(monkeypatch, "shop", "staging", "deploy", "--secrets", "deploy")

    assert str(code).endswith(
        "/environments/staging/shop/fnox.toml isn't a valid secrets file;"
        " run `mise run //deploy:check`"
    )
    assert not task.exists()


def test_run_ignores_the_secrets_file_without_secrets(
    repo: Path, task: Path, keys: Keys, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Locally, a task brings its own credentials.
    encrypt(keys, {"deploy": {"TOKEN": "deploy-token"}}, tmp_path)
    monkeypatch.delenv("FNOX_AGE_KEY", raising=False)
    no_fnox(monkeypatch)

    assert run_task(monkeypatch, "shop", "staging", "deploy") == 0


def test_run_masks_decrypted_secrets_in_the_task_s_output(
    repo: Path,
    keys: Keys,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    # Actions knows only GitHub's secrets, so run masks these itself, and
    # never prints one to have Actions mask it.
    encrypt(keys, {"deploy": {"TOKEN": "deploy-token", "PEM": "first\nsecond"}}, tmp_path)
    monkeypatch.setenv("FNOX_AGE_KEY", keys.private("deploy"))
    script = (
        "import os, sys\n"
        "print('token', os.environ['TOKEN'])\n"
        "print('pem', os.environ['PEM'], file=sys.stderr)\n"
        "sys.exit(4)\n"
    )
    monkeypatch.setattr(deploy, "task_command", lambda root, name: [sys.executable, "-c", script])

    assert run_task(monkeypatch, "shop", "staging", "deploy", "--secrets", "deploy") == 4

    printed = capfd.readouterr()
    text = printed.out + printed.err
    assert "token ***" in text
    assert "pem ***" in text
    for value in ("deploy-token", "first", "second"):
        assert value not in text


def test_run_logs_the_task_s_output_and_outcome(
    repo: Path, task: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "preview"
    monkeypatch.setenv("FAIL", "please")

    assert run_task(monkeypatch, "shop", "staging", "preview", "--log", str(log)) == 3

    # Both streams; their order is the stand-in's buffering.
    lines = sorted((log / "output.log").read_text().splitlines())
    assert lines == ["\x1b[1mwarned\x1b[0m", "ran apps/shop:preview"]
    assert (log / "outcome").read_text() == "failure\n"


def test_run_logs_success(
    repo: Path, task: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "preview"

    assert run_task(monkeypatch, "shop", "staging", "preview", "--log", str(log)) == 0

    assert (log / "outcome").read_text() == "success\n"


def given_secrets(monkeypatch: pytest.MonkeyPatch, secrets: dict[str, str]) -> None:
    """Stand in for the Deployment's secrets file and its key."""
    monkeypatch.setattr(deploy, "deployment_secrets", lambda *args: secrets)


def test_run_masks_secrets_in_the_log(
    repo: Path, task: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "preview"
    # A secret that starts another must not leave the other's end behind.
    given_secrets(monkeypatch, {"LEAK": "tok-abcdef", "SHORT": "tok", "EMPTY": ""})

    args = ("shop", "staging", "preview", "--secrets", "preview", "--log", str(log))
    assert run_task(monkeypatch, *args) == 0

    text = (log / "output.log").read_text()
    assert "leaked ***\n" in text
    assert "tok" not in text
    assert "abcdef" not in text
    assert "ran apps/shop:preview" in text


def test_run_masks_each_line_of_a_multi_line_secret(
    repo: Path, task: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "preview"
    given_secrets(monkeypatch, {"LEAK": "first\nsecond"})

    args = ("shop", "staging", "preview", "--secrets", "preview", "--log", str(log))
    assert run_task(monkeypatch, *args) == 0

    text = (log / "output.log").read_text()
    assert "first" not in text
    assert "second" not in text


def test_run_if_present_runs_a_task_the_app_has(
    repo: Path, task: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert run_task(monkeypatch, "shop", "staging", "deploy", "--if-present") == 0

    assert json.loads(task.read_text())["task"] == "apps/shop:deploy"


@pytest.fixture
def checkout(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A second checkout, as of an older release: there the shop has only
    `preview`, and the site isn't an app yet."""
    old = tmp_path / "release"
    git("worktree", "add", "-q", "--detach", str(old))
    git("-C", str(old), "rm", "-q", "-r", "apps/site")
    git("-C", str(old), "commit", "-q", "-m", "chore: before the site")
    tasks = {"//apps/shop:preview", "//apps/tool:test"}
    monkeypatch.setattr(
        release, "task_names", lambda: tasks if Path.cwd() == old.resolve() else TASKS
    )
    return old


def test_run_in_a_checkout_runs_its_task_there(
    repo: Path, checkout: Path, task: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert run_task(monkeypatch, "shop", "staging", "preview", "--checkout", str(checkout)) == 0

    ran = json.loads(task.read_text())
    assert ran["task"] == "apps/shop:preview"
    assert ran["cwd"] == str(checkout.resolve())
    # The Deployment's pin and config are the pinning checkout's.
    assert ran["env"]["DEPLOY_DEPLOYMENT_DIR"] == str(repo.resolve() / "environments/staging/shop")


def test_run_in_a_checkout_fails_clearly_without_the_task(
    repo: Path, checkout: Path, task: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "deploy"

    code = run_task(
        monkeypatch, "shop", "staging", "deploy", "--checkout", str(checkout), "--log", str(log)
    )

    message = f"shop has no deploy task in {checkout.resolve()}: is its release too old to deploy?"
    assert code == message
    assert not task.exists()
    assert (log / "outcome").read_text() == "failure\n"
    assert message in (log / "output.log").read_text()


def test_run_in_a_checkout_if_present_passes_without_the_task(
    repo: Path, checkout: Path, task: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    args = ("shop", "staging", "deploy", "--checkout", str(checkout), "--if-present")

    assert run_task(monkeypatch, *args) == 0

    assert not task.exists()


def test_run_in_a_checkout_without_the_app_fails_clearly(
    repo: Path, checkout: Path, task: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code = run_task(monkeypatch, "site", "staging", "pages", "--checkout", str(checkout))

    assert code == f"site isn't an app in {checkout.resolve()}"


def test_run_if_present_passes_without_the_task(
    repo: Path, task: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert run_task(monkeypatch, "shop", "staging", "smoke", "--if-present") == 0

    assert not task.exists()


class FakeIssues:
    """Stands in for release.github for `comment` and `issue`: serves
    `comments` and `issues` a page at a time, and records each request."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, object, str | None]] = []
        self.comments: list[dict[str, object]] = []
        self.issues: list[dict[str, object]] = []

    def __call__(self, path: str, body: object = None, method: str | None = None) -> object:
        self.requests.append((path, body, method))
        if body is None:
            listed = self.comments if "/comments?" in path else self.issues
            page = int(path.rsplit("page=", 1)[1])
            return listed[(page - 1) * 100 : page * 100]
        if path == "/repos/owner/lab/issues":
            return {"number": 9, "html_url": "https://github.com/owner/lab/issues/9"}
        return {"id": 5, "html_url": "https://github.com/owner/lab/pull/7#issuecomment-5"}

    def writes(self) -> list[tuple[str, object, str | None]]:
        return [request for request in self.requests if request[1] is not None]


@pytest.fixture
def issues(repo: Path, monkeypatch: pytest.MonkeyPatch) -> FakeIssues:
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/lab")
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    fake = FakeIssues()
    monkeypatch.setattr(release, "github", fake)
    return fake


def preview_log(tmp_path: Path, text: str, outcome: str = "success") -> str:
    """The directory `run --log` writes: the output, and how the task ended."""
    log = tmp_path / "preview"
    log.mkdir()
    (log / "output.log").write_text(text)
    (log / "outcome").write_text(f"{outcome}\n")
    return str(log)


def test_comment_posts_the_preview(
    issues: FakeIssues, tmp_path: Path, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = preview_log(tmp_path, "\x1b[32m+ create\x1b[0m worker\n")

    cli(monkeypatch, "comment", "shop", "staging", "7", log)

    [(path, body, method)] = issues.writes()
    assert (path, method) == ("/repos/owner/lab/issues/7/comments", None)
    assert isinstance(body, dict)
    text = body["body"]
    assert text.startswith("<!-- deploy preview: shop/staging -->\n")
    assert "Preview of shop in staging: success" in text
    assert "+ create worker" in text
    assert "\x1b" not in text
    assert "https://github.com/owner/lab/actions/runs/42" in text
    assert outputs(output)["comment"] == {
        "id": 5,
        "url": "https://github.com/owner/lab/pull/7#issuecomment-5",
    }


def test_comment_updates_its_own_comment(
    issues: FakeIssues, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    issues.comments = [{"id": n, "body": "other"} for n in range(100)] + [
        {"id": 200, "body": "<!-- deploy preview: shop/production -->\nold"},
        {"id": 300, "body": "<!-- deploy preview: shop/staging -->\nold"},
    ]

    cli(monkeypatch, "comment", "shop", "staging", "7", preview_log(tmp_path, "boom", "failure"))

    [(path, body, method)] = issues.writes()
    assert (path, method) == ("/repos/owner/lab/issues/comments/300", "PATCH")
    assert isinstance(body, dict)
    assert "Preview of shop in staging: failure" in body["body"]


def test_comment_keeps_the_end_of_a_long_preview(
    issues: FakeIssues, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = preview_log(tmp_path, "first line\n" + "x" * deploy.MAX_LOG + "\n```\nthe end\n")

    cli(monkeypatch, "comment", "shop", "staging", "7", log)

    [(_, body, _)] = issues.writes()
    assert isinstance(body, dict)
    text = body["body"]
    assert "first line" not in text
    assert "the start is cut" in text
    assert "````text\n" in text  # a fence longer than any in the output
    assert text.index("the end") < text.rindex("````")
    assert len(text) < 65_536


def test_comment_reports_a_preview_that_never_ran(
    issues: FakeIssues, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli(monkeypatch, "comment", "shop", "staging", "7", str(tmp_path / "missing"))

    [(_, body, _)] = issues.writes()
    assert isinstance(body, dict)
    assert "Preview of shop in staging: failure" in body["body"]


@pytest.mark.parametrize(
    ("stage", "title", "says"),
    [
        ("smoke", "Smoke check failed: shop v1.2.0 in staging", "smoke check"),
        ("promote", "Promote failed: shop v1.2.0 from staging", "next environment"),
    ],
)
def test_issue_names_the_stage_that_failed(
    issues: FakeIssues, stage: str, title: str, says: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli(monkeypatch, "issue", stage, "shop", "staging", "1.2.0")

    [(_, body, _)] = issues.writes()
    assert isinstance(body, dict)
    assert body["title"] == title
    assert says in body["body"]


def test_issue_opens_one_for_a_failed_deploy(
    issues: FakeIssues, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli(monkeypatch, "issue", "deploy", "shop", "staging", "1.2.0")

    [(path, body, _)] = issues.writes()
    assert path == "/repos/owner/lab/issues"
    assert isinstance(body, dict)
    assert body["title"] == "Deploy failed: shop v1.2.0 to staging"
    assert "https://github.com/owner/lab/actions/runs/42" in body["body"]
    assert outputs(output)["issue"] == {"number": 9, "url": "https://github.com/owner/lab/issues/9"}


def test_issue_comments_on_the_open_one(
    issues: FakeIssues, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drift = {"number": 4, "title": "Drift check failed: shop in production", "html_url": "u4"}
    issues.issues = [
        {**drift, "number": 3, "pull_request": {}},  # a pull request with the same title
        drift,
    ]

    cli(monkeypatch, "issue", "drift", "shop", "production", "1.0.0")

    [(path, body, _)] = issues.writes()
    assert path == "/repos/owner/lab/issues/4/comments"
    assert isinstance(body, dict)
    assert "differs from its stack" in body["body"]
    assert outputs(output)["issue"] == {"number": 4, "url": "u4"}


CHANGELOG = """\
# Changelog

## shop [v1.3.0](https://github.com/owner/lab/releases/tag/shop-v1.3.0) (2026-12-03)

### Features

- Three

## shop [v1.2.0](https://github.com/owner/lab/releases/tag/shop-v1.2.0) (2026-12-02)

### Features

- Two

## shop [v1.1.0](https://github.com/owner/lab/releases/tag/shop-v1.1.0) (2026-12-01)

### Features

- One

## shop-1.0.0 (2026-11-30)

### Features

- Zero
"""


class FakeGitHub:
    """Stands in for release.github: records each request and answers it.

    `pulls` are the open pull requests a search for one finds.
    """

    def __init__(self) -> None:
        self.requests: list[tuple[str, object]] = []
        self.pulls: list[dict[str, object]] = []
        # The open pull request's autoMergeRequest; None when auto-merge is off.
        self.auto_merge_request: dict[str, object] | None = None

    def __call__(self, path: str, body: object = None) -> object:
        self.requests.append((path, body))
        if path.startswith("/repos/owner/lab/pulls?"):
            return self.pulls
        if path == "/repos/owner/lab/pulls":
            return {"number": 7, "node_id": "PR_7", "html_url": "https://github.com/pull/7"}
        if path == "/graphql" and isinstance(body, dict) and body["query"].startswith("query"):
            return {"data": {"node": {"autoMergeRequest": self.auto_merge_request}}}
        if path == "/graphql":
            return {"data": {}}
        raise AssertionError(f"unexpected request {path}")

    def mutations(self) -> list[tuple[str, object]]:
        """Each GraphQL mutation sent: its name and variables."""
        sent = []
        for path, body in self.requests:
            query = body["query"] if path == "/graphql" and isinstance(body, dict) else ""
            if query.startswith("mutation"):
                assert isinstance(body, dict)
                name = query.split("(", 1)[1].split("(")[0].split()[-1]
                sent.append((name, body["variables"]))
        return sent


@pytest.fixture
def github(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    """The repository with the shop's changelog, pushed to a bare origin, and a
    fake GitHub for it."""
    write("apps/shop/CHANGELOG.md", CHANGELOG)
    commit_all("chore(release): shop v1.3.0")
    for version in ("1.2.0", "1.3.0"):
        git("tag", f"shop-v{version}")
    origin = tmp_path / "origin.git"
    git("clone", "-q", "--bare", str(repo), str(origin))
    git("remote", "add", "origin", str(origin))
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/lab")
    fake = FakeGitHub()
    monkeypatch.setattr(release, "github", fake)
    return fake


def on_origin(*args: str) -> str:
    return git("--git-dir", git("remote", "get-url", "origin").strip(), *args)


def branches() -> list[str]:
    """The origin's branches."""
    return on_origin("for-each-ref", "--format=%(refname:short)", "refs/heads").split()


def pin(branch: str, environment: str, app: str) -> str:
    """deployment.toml on the origin's `branch`."""
    return on_origin("show", f"{branch}:environments/{environment}/{app}/deployment.toml")


def opened(fake: FakeGitHub) -> dict[str, object]:
    """The body of the pull request the bot created."""
    [body] = [body for path, body in fake.requests if path == "/repos/owner/lab/pulls"]
    assert isinstance(body, dict)
    return body


def test_open_proposes_the_first_environment(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli(monkeypatch, "open", "shop", "1.2.0")

    branch = "deploy/staging/shop"
    assert pin(branch, "staging", "shop") == 'version = "1.2.0"\n'
    # Only the pin changes, on top of main.
    assert on_origin("rev-parse", f"{branch}~1") == on_origin("rev-parse", "main")
    assert on_origin("diff", "--name-only", "main", branch) == (
        "environments/staging/shop/deployment.toml\n"
    )
    assert on_origin("log", "-1", "--format=%s", branch) == (
        "chore(deploy): shop v1.2.0 to staging\n"
    )
    assert opened(github) == {
        "title": "chore(deploy): shop v1.2.0 to staging",
        "head": branch,
        "base": "main",
        "body": (
            "## shop [v1.2.0](https://github.com/owner/lab/releases/tag/shop-v1.2.0)"
            " (2026-12-02)\n\n### Features\n\n- Two\n"
        ),
    }
    assert outputs(output) == {"pull_request": {"number": 7, "url": "https://github.com/pull/7"}}


def test_open_keeps_the_rest_of_deployment_toml(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        "environments/staging/shop/deployment.toml",
        '# The shop release staging runs.\nversion = "1.1.0"\nauto_merge = true\n',
    )
    commit_all("chore: describe the pin")
    git("push", "-q", "origin", "main")

    cli(monkeypatch, "open", "shop", "1.2.0")

    assert pin("deploy/staging/shop", "staging", "shop") == (
        '# The shop release staging runs.\nversion = "1.2.0"\nauto_merge = true\n'
    )


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ('version="1.1.0"\n', 'version = "1.2.0"\n'),
        ("version = '1.1.0'\n", 'version = "1.2.0"\n'),
        ('version = "1.1.0"  # the pin\n', 'version = "1.2.0"  # the pin\n'),
        # Only the top-level key, never one in a table.
        (
            'auto_merge = true\n\n[notes]\nversion = "9"\n',
            'version = "1.2.0"\nauto_merge = true\n\n[notes]\nversion = "9"\n',
        ),
        # Under the opening comment when a blank line, a table or the end
        # follows it, so it stays a comment about the file...
        ("# A.\n\nauto_merge = true\n", '# A.\nversion = "1.2.0"\n\nauto_merge = true\n'),
        ("# A.\n[notes]\nx = 1\n", '# A.\nversion = "1.2.0"\n[notes]\nx = 1\n'),
        ("# A.\n# B.\n", '# A.\n# B.\nversion = "1.2.0"\n'),
        ("# A.", '# A.\nversion = "1.2.0"\n'),
        # ...else at the top, leaving a comment on the key after it.
        ("# Reviewed.\nauto_merge = true\n", 'version = "1.2.0"\n# Reviewed.\nauto_merge = true\n'),
        ("", 'version = "1.2.0"\n'),
    ],
)
def test_a_pin_writes_only_the_top_level_version(before: str, after: str) -> None:
    assert deploy.with_version(Path("deployment.toml"), before, "1.2.0") == after


def test_a_pin_it_can_t_write_safely_exits() -> None:
    with pytest.raises(SystemExit) as exit:
        deploy.with_version(Path("deployment.toml"), 'version = """1.1.0"""\n', "1.2.0")

    assert exit.value.code == (
        "deployment.toml: couldn't pin 1.2.0 safely: make its top-level version"
        ' a line of its own, version = "<version>"'
    )


def test_open_lists_the_notes_of_skipped_versions_newest_first(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli(monkeypatch, "open", "shop", "1.3.0")

    body = opened(github)["body"]
    assert isinstance(body, str)
    assert [line for line in body.splitlines() if line.startswith("- ")] == ["- Three", "- Two"]


def test_open_force_updates_the_branch_and_its_pull_request(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli(monkeypatch, "open", "shop", "1.2.0")
    write("apps/shop/file", "a change on main since\n")
    commit_all("feat(shop): change the shop")
    git("push", "-q", "origin", "main")
    github.requests.clear()
    github.pulls = [{"number": 7, "node_id": "PR_7", "html_url": "https://github.com/pull/7"}]

    cli(monkeypatch, "open", "shop", "1.3.0")

    branch = "deploy/staging/shop"
    assert pin(branch, "staging", "shop") == 'version = "1.3.0"\n'
    assert on_origin("rev-parse", f"{branch}~1") == on_origin("rev-parse", "main")
    assert ("/repos/owner/lab/pulls?head=owner:deploy/staging/shop&base=main&state=open", None) in (
        github.requests
    )
    assert not [path for path, _ in github.requests if path == "/repos/owner/lab/pulls"]
    update = github.mutations()[0]
    assert update[0] == "updatePullRequest"
    assert isinstance(update[1], dict)
    assert update[1]["id"] == "PR_7"
    assert update[1]["title"] == "chore(deploy): shop v1.3.0 to staging"
    assert "- Three" in update[1]["body"]


def test_open_enables_auto_merge_when_the_deployment_does(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli(monkeypatch, "open", "shop", "1.2.0")

    assert github.mutations() == [("enablePullRequestAutoMerge", {"id": "PR_7"})]


def test_open_leaves_auto_merge_off_when_the_deployment_does(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write("environments/staging/shop/deployment.toml", 'version = "1.1.0"\nauto_merge = false\n')
    commit_all("chore: review the shop's staging deploys")
    git("push", "-q", "origin", "main")

    cli(monkeypatch, "open", "shop", "1.2.0")

    assert opened(github)["title"] == "chore(deploy): shop v1.2.0 to staging"
    assert github.mutations() == []


def test_open_does_nothing_when_the_pin_is_the_version(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli(monkeypatch, "open", "shop", "1.1.0")

    assert github.requests == []
    assert branches() == ["main"]
    assert outputs(output) == {"pull_request": None}


def test_open_skips_an_app_with_no_deployment(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli(monkeypatch, "open", "tool", "1.0.0")

    assert github.requests == []
    assert branches() == ["main"]
    assert outputs(output) == {"pull_request": None}


def test_promote_proposes_the_next_environment(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli(monkeypatch, "promote", "shop", "staging", "1.1.0")

    branch = "deploy/production/shop"
    assert pin(branch, "production", "shop") == 'version = "1.1.0"\n'
    assert on_origin("rev-parse", f"{branch}~1") == on_origin("rev-parse", "main")
    assert opened(github) == {
        "title": "chore(deploy): shop v1.1.0 to production",
        "head": branch,
        "base": "main",
        "body": (
            "## shop [v1.1.0](https://github.com/owner/lab/releases/tag/shop-v1.1.0)"
            " (2026-12-01)\n\n### Features\n\n- One\n"
        ),
    }
    # Production has no auto_merge: a person merges it.
    assert github.mutations() == []
    assert outputs(output) == {"pull_request": {"number": 7, "url": "https://github.com/pull/7"}}


def test_promote_does_nothing_at_the_end_of_the_chain(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli(monkeypatch, "promote", "shop", "production", "1.0.0")

    assert github.requests == []
    assert branches() == ["main"]
    assert outputs(output) == {"pull_request": None}


def test_promote_does_nothing_for_a_single_environment_app(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git("tag", "site-v2.0.0")
    deployment("staging", "site", "2.0.0", stack=False)
    commit_all("chore(deploy): site v2.0.0 to staging")
    git("push", "-q", "origin", "main")

    cli(monkeypatch, "promote", "site", "staging", "2.0.0")

    assert github.requests == []
    assert branches() == ["main"]
    assert outputs(output) == {"pull_request": None}


def test_promote_does_nothing_when_the_pin_has_moved_on(
    github: FakeGitHub,
    output: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # 1.2.0 merged to staging while 1.1.0's deploy job ran: 1.2.0 isn't
    # tested yet, and 1.1.0 is no longer what staging runs.
    bump("staging", "shop", "1.2.0")
    git("push", "-q", "origin", "main")

    cli(monkeypatch, "promote", "shop", "staging", "1.1.0")

    assert github.requests == []
    assert branches() == ["main"]
    assert outputs(output) == {"pull_request": None}
    assert "staging" in capsys.readouterr().err


def test_promote_does_nothing_when_the_next_pin_is_newer(
    github: FakeGitHub,
    output: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Staging was rolled back to 1.1.0 by reverting its Deploy pull request;
    # production stays on 1.2.0 until its own is reverted.
    bump("production", "shop", "1.2.0")
    git("push", "-q", "origin", "main")

    cli(monkeypatch, "promote", "shop", "staging", "1.1.0")

    assert github.requests == []
    assert branches() == ["main"]
    assert outputs(output) == {"pull_request": None}
    assert "1.2.0" in capsys.readouterr().err


def test_open_pins_an_unpinned_deployment(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        "environments/staging/shop/deployment.toml",
        "# The shop release staging runs.\n# None yet.\n\n# Reviewed.\nauto_merge = false\n",
    )
    commit_all("chore: set up the shop in staging, with nothing deployed")
    git("push", "-q", "origin", "main")

    cli(monkeypatch, "open", "shop", "1.2.0")

    # The pin goes under the file's opening comment, before any table.
    assert pin("deploy/staging/shop", "staging", "shop") == (
        '# The shop release staging runs.\n# None yet.\nversion = "1.2.0"\n'
        "\n# Reviewed.\nauto_merge = false\n"
    )
    body = opened(github)["body"]
    assert isinstance(body, str)
    # Nothing ran there before, so every release up to it is new.
    notes = [line for line in body.splitlines() if line.startswith("- ")]
    assert notes == ["- Two", "- One", "- Zero"]
    assert github.mutations() == []


def test_a_first_pin_s_notes_stop_well_under_github_s_limit(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(
        "apps/shop/CHANGELOG.md",
        "# Changelog\n\n"
        + "".join(
            f"## shop [v1.{n}.0](https://github.com/owner/lab/releases/tag/shop-v1.{n}.0)"
            f" (2026-12-02)\n\n### Features\n\n- {n}: {'x' * 1000}\n\n"
            for n in range(200, -1, -1)
        ),
    )
    unpin("staging", "shop")
    commit_all("chore(release): shop v1.200.0")
    git("push", "-q", "origin", "main")

    cli(monkeypatch, "open", "shop", "1.200.0")

    body = opened(github)["body"]
    assert isinstance(body, str)
    # GitHub refuses a body over 65,536 characters: the newest notes, then a link.
    assert 45_000 < len(body) < 51_000
    assert body.startswith("## shop [v1.200.0]")
    assert body.endswith(
        "Older releases are in [shop's changelog]"
        "(https://github.com/owner/lab/blob/shop-v1.200.0/apps/shop/CHANGELOG.md).\n"
    )


def test_promote_pins_an_unpinned_next_environment(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unpin("production", "shop")
    commit_all("chore: set up the shop in production, with nothing deployed")
    git("push", "-q", "origin", "main")

    cli(monkeypatch, "promote", "shop", "staging", "1.1.0")

    assert pin("deploy/production/shop", "production", "shop") == (
        '# No release yet.\nversion = "1.1.0"\n'
    )
    assert outputs(output) == {"pull_request": {"number": 7, "url": "https://github.com/pull/7"}}


def test_promote_does_nothing_from_an_unpinned_environment(
    github: FakeGitHub,
    output: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Staging's first pin was reverted while its deploy job ran.
    unpin("staging", "shop")
    commit_all('Revert "chore(deploy): shop v1.1.0 to staging"')
    git("push", "-q", "origin", "main")

    cli(monkeypatch, "promote", "shop", "staging", "1.1.0")

    assert github.requests == []
    assert branches() == ["main"]
    assert outputs(output) == {"pull_request": None}
    assert capsys.readouterr().err == (
        "shop has no release pinned in staging now, not 1.1.0: not promoting it\n"
    )


def test_open_does_nothing_when_the_pin_is_newer(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli(monkeypatch, "open", "shop", "1.0.0")

    assert github.requests == []
    assert branches() == ["main"]
    assert outputs(output) == {"pull_request": None}


def test_open_compares_versions_by_number(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As strings, "1.10.0" sorts before "1.9.0".
    bump("staging", "shop", "1.9.0")
    git("push", "-q", "origin", "main")
    write("apps/shop/CHANGELOG.md", "# Changelog\n\n## shop [v1.10.0](x) (2026-12-04)\n\n- Ten\n")
    commit_all("chore(release): shop v1.10.0")
    git("push", "-q", "origin", "main")

    cli(monkeypatch, "open", "shop", "1.10.0")

    assert pin("deploy/staging/shop", "staging", "shop") == 'version = "1.10.0"\n'


@pytest.mark.parametrize(
    ("older", "newer"),
    [
        ("1.9.0", "1.10.0"),
        ("1.0.0-rc.1", "1.0.0"),
        ("1.0.0-alpha", "1.0.0-alpha.1"),
        ("1.0.0-alpha.1", "1.0.0-beta"),
        ("1.0.0-beta.2", "1.0.0-beta.11"),
        ("1.0.0-11", "1.0.0-rc"),
    ],
)
def test_versions_order_as_semver_does(older: str, newer: str) -> None:
    assert deploy.version_key(older) < deploy.version_key(newer)


def test_build_metadata_doesn_t_change_a_version() -> None:
    assert deploy.version_key("1.0.0+build.5") == deploy.version_key("1.0.0")


class Calls:
    """Records each command release.run starts, and the environment it adds."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls: list[tuple[tuple[str, ...], dict[str, str]]] = []
        real = release.run

        def run(*args: str, env: dict[str, str] | None = None) -> str:
            self.calls.append((args, dict(env or {})))
            return real(*args, env=env)

        monkeypatch.setattr(release, "run", run)

    def push(self) -> tuple[tuple[str, ...], dict[str, str]]:
        [call] = [call for call in self.calls if call[0][:2] == ("git", "push")]
        return call


TOKEN = "ghs_s3cr3tvalue"
BASIC = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()


def test_open_pushes_with_gh_token_in_a_header(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GH_TOKEN", TOKEN)
    monkeypatch.delenv("GIT_CONFIG_COUNT", raising=False)
    calls = Calls(monkeypatch)

    cli(monkeypatch, "open", "shop", "1.2.0")

    args, env = calls.push()
    url = git("remote", "get-url", "origin").strip()
    # Keyed to origin's URL, so it outranks the header actions/checkout
    # persists for the host.
    assert env == {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": f"http.{url}.extraheader",
        "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {BASIC}",
    }
    for args, _ in calls.calls:
        assert not [arg for arg in args if TOKEN in arg or BASIC in arg]
    assert pin("deploy/staging/shop", "staging", "shop") == 'version = "1.2.0"\n'


def test_open_keeps_git_config_from_the_environment(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GH_TOKEN", TOKEN)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.askPass")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "")
    calls = Calls(monkeypatch)

    cli(monkeypatch, "open", "shop", "1.2.0")

    _, env = calls.push()
    assert env["GIT_CONFIG_COUNT"] == "2"
    assert env["GIT_CONFIG_VALUE_1"] == f"AUTHORIZATION: basic {BASIC}"


def test_open_pushes_with_origin_s_credentials_without_gh_token(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GH_TOKEN", raising=False)
    calls = Calls(monkeypatch)

    cli(monkeypatch, "open", "shop", "1.2.0")

    assert calls.push()[1] == {}


def test_a_failed_push_doesn_t_print_the_token(
    github: FakeGitHub,
    output: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GH_TOKEN", TOKEN)
    hook = Path(git("remote", "get-url", "origin").strip()) / "hooks" / "pre-receive"
    write(str(hook), "#!/bin/sh\necho rejected >&2\nexit 1\n")
    hook.chmod(0o755)

    with pytest.raises(SystemExit) as exit:
        cli(monkeypatch, "open", "shop", "1.2.0")

    message = str(exit.value.code)
    assert "couldn't push deploy/staging/shop" in message
    printed = capsys.readouterr()
    for text in (message, printed.out, printed.err):
        assert TOKEN not in text
        assert BASIC not in text


def test_open_disables_auto_merge_the_deployment_no_longer_wants(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write("environments/staging/shop/deployment.toml", 'version = "1.1.0"\nauto_merge = false\n')
    commit_all("chore: review the shop's staging deploys")
    git("push", "-q", "origin", "main")
    github.pulls = [{"number": 7, "node_id": "PR_7", "html_url": "https://github.com/pull/7"}]
    github.auto_merge_request = {"enabledAt": "2026-12-01T00:00:00Z"}

    cli(monkeypatch, "open", "shop", "1.2.0")

    assert [name for name, _ in github.mutations()] == [
        "updatePullRequest",
        "disablePullRequestAutoMerge",
    ]
    assert github.mutations()[1][1] == {"id": "PR_7"}


def test_open_leaves_a_pull_request_without_auto_merge_alone(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write("environments/staging/shop/deployment.toml", 'version = "1.1.0"\nauto_merge = false\n')
    commit_all("chore: review the shop's staging deploys")
    git("push", "-q", "origin", "main")
    github.pulls = [{"number": 7, "node_id": "PR_7", "html_url": "https://github.com/pull/7"}]

    cli(monkeypatch, "open", "shop", "1.2.0")

    assert [name for name, _ in github.mutations()] == ["updatePullRequest"]


def test_changed_lists_every_deployment_after_a_zero_before(
    repo: Path, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A push that creates the branch has no commit before it.
    cli(monkeypatch, "changed", "0" * 40, "HEAD")

    assert outputs(output) == {
        "deployments": [
            shop("production", "1.0.0", "shop-1.0.0"),
            shop("staging", "1.1.0", "shop-v1.1.0"),
        ]
    }


def test_changed_explains_a_commit_the_clone_lacks(
    repo: Path, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = "1" * 40

    with pytest.raises(SystemExit) as exit:
        cli(monkeypatch, "changed", missing, "HEAD")

    message = str(exit.value.code)
    assert missing in message
    assert "fetch depth" in message


def test_list_names_a_deployment_whose_app_is_gone(
    repo: Path, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    deployment("staging", "gone", "1.0.0")

    with pytest.raises(SystemExit) as exit:
        cli(monkeypatch, "list")

    assert exit.value.code == "environments/staging/gone: gone isn't an app"


def test_open_names_a_deployment_whose_app_is_gone(
    github: FakeGitHub, output: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    deployment("staging", "gone", "1.0.0")
    commit_all("chore(deploy): gone v1.0.0 to staging")
    git("push", "-q", "origin", "main")

    with pytest.raises(SystemExit) as exit:
        cli(monkeypatch, "open", "gone", "1.1.0")

    assert exit.value.code == "environments/staging/gone: gone isn't an app"
    assert github.requests == []


def test_run_drops_the_deploy_tooling_s_python_path(
    repo: Path, task: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # deploy's mise env sets PYTHONPATH for deploy.py; an app's task brings its own.
    monkeypatch.setenv("PYTHONPATH", "/deploy:/release")

    assert run_task(monkeypatch, "shop", "staging", "deploy") == 0

    assert "PYTHONPATH" not in json.loads(task.read_text())["env"]


def test_checkout_adds_a_worktree_of_a_tag_from_origin(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write("apps/shop/file", "after the release\n")
    commit_all("feat(shop): after the release")
    git("tag", "-d", "shop-v1.3.0")  # as in CI, whose checkout has no tags
    monkeypatch.setenv("GH_TOKEN", TOKEN)
    calls = Calls(monkeypatch)
    where = tmp_path / "release"

    cli(monkeypatch, "checkout", "shop-v1.3.0", str(where))

    assert (where / "apps/shop/file").read_text() == ""
    assert git("-C", str(where), "rev-parse", "HEAD") == on_origin("rev-parse", "shop-v1.3.0")
    [(_, env)] = [call for call in calls.calls if call[0][:2] == ("git", "fetch")]
    assert env["GIT_CONFIG_VALUE_0"] == f"AUTHORIZATION: basic {BASIC}"
    for args, _ in calls.calls:
        assert not [arg for arg in args if TOKEN in arg or BASIC in arg]


def test_checkout_fails_clearly_without_the_tag(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit) as exit:
        cli(monkeypatch, "checkout", "shop-v9.9.9", str(tmp_path / "release"))

    assert str(exit.value.code).startswith("couldn't fetch shop-v9.9.9 from origin: ")
    assert not (tmp_path / "release").exists()


def test_run_logs_why_its_secrets_failed(
    repo: Path, task: Path, keys: Keys, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    encrypt(keys, {"preview": {"TOKEN": "token"}}, tmp_path)
    monkeypatch.delenv("FNOX_AGE_KEY", raising=False)
    log = tmp_path / "preview"

    code = run_task(
        monkeypatch, "shop", "staging", "preview", "--secrets", "preview", "--log", str(log)
    )

    message = (
        "shop-staging-preview has no FNOX_AGE_KEY; run `mise run //deploy:setup -- staging shop`"
    )
    assert code == message
    assert (log / "outcome").read_text() == "failure\n"
    assert message in (log / "output.log").read_text()


def test_run_in_a_checkout_reads_the_pinning_checkout_s_secrets_file(
    repo: Path,
    checkout: Path,
    task: Path,
    keys: Keys,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Only the pinning checkout has the file, so rotating a token needs no release.
    encrypt(keys, {"preview": {"TOKEN": "preview-token"}}, tmp_path)
    monkeypatch.setenv("FNOX_AGE_KEY", keys.private("preview"))

    args = ("shop", "staging", "preview", "--secrets", "preview", "--checkout", str(checkout))
    assert run_task(monkeypatch, *args) == 0

    assert json.loads(task.read_text())["env"]["TOKEN"] == "preview-token"


@pytest.mark.parametrize("profile", ["deploy", "preview"])
def test_a_pages_app_without_a_secrets_file_builds_with_an_empty_key(
    valid: Path, task: Path, monkeypatch: pytest.MonkeyPatch, profile: str
) -> None:
    # Its GitHub environment has no FNOX_AGE_KEY, and its preview runs in none.
    monkeypatch.setenv("FNOX_AGE_KEY", "")
    no_fnox(monkeypatch)

    assert run_task(monkeypatch, "site", "production", "pages", "--secrets", profile) == 0

    ran = json.loads(task.read_text())
    assert ran["task"] == "apps/site:pages"
    assert "FNOX_AGE_KEY" not in ran["env"]
