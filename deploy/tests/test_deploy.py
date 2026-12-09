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


def origin_with_tag(repo: Path, tmp_path: Path, tag: str) -> None:
    """Give the repository an origin, a bare clone with `tag` added."""
    origin = tmp_path / "origin.git"
    git("clone", "-q", "--bare", str(repo), str(origin))
    git("-C", str(origin), "tag", tag, "main")
    git("remote", "add", "origin", str(origin))


def test_local_tags_need_no_origin(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Every pin's tag is local, so the check never reads the origin.
    git("remote", "add", "origin", str(tmp_path / "nowhere.git"))

    assert check(monkeypatch, capsys) == []


def test_an_unreachable_origin_is_reported(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    git("remote", "add", "origin", str(tmp_path / "nowhere.git"))
    deployment("staging", "shop", "1.2.0")

    [line] = check(monkeypatch, capsys)
    assert line.startswith("couldn't read origin's tags: fatal: ")


def test_a_tag_only_the_origin_has_counts(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # CI's test jobs check out one commit, without tags.
    origin_with_tag(repo, tmp_path, "shop-v1.2.0")
    deployment("staging", "shop", "1.2.0")

    assert check(monkeypatch, capsys) == []


def test_a_legacy_tag_only_the_origin_has_counts(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    origin_with_tag(repo, tmp_path, "shop-1.2.0")
    deployment("staging", "shop", "1.2.0")

    assert check(monkeypatch, capsys) == []


def test_a_deployment_without_deployment_toml_fails(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    Path("environments/staging/shop/deployment.toml").unlink()

    assert check(monkeypatch, capsys) == ["environments/staging/shop: deployment.toml is missing"]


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


def test_a_pages_app_with_no_deployment_passes_for_now(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The site has a `pages` task and no Deployment: the release workflow
    # deploys Pages apps until #238 moves them onto the deploy flow.
    assert not Path("environments/staging/site").exists()

    assert check(monkeypatch, capsys) == []


def test_every_problem_is_reported(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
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
    }
    assert deploy.describe(site, apps, TASKS, tags) == {
        "app": "site",
        "environment": "staging",
        "version": "2.0.0",
        "tag": "site-v2.0.0",
        "kind": "pages",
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
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secrets_file(SECRETS_FILE)

    assert check(monkeypatch, capsys) == []


def test_a_secrets_file_that_isn_t_toml_fails(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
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
    repo: Path,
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
    repo: Path,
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
    repo: Path,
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
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    deployment("production", "site", "1.0.0", stack=False)
    git("tag", "site-v1.0.0")
    secrets_file(SECRETS_FILE, "environments/production/site")

    assert check(monkeypatch, capsys) == [
        "environments/production/site: fnox.toml has profile `preview`, but site has no"
        " `preview` task, so no preview GitHub environment"
    ]
