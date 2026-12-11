import json
import subprocess

import ci_plan


def task(name: str, project: str, *dependencies: tuple[str, str]) -> dict:
    """A task entry as `mise run --affected-json` prints it."""
    return {
        "name": name,
        "projects": [project],
        "dependencies": [{"name": n, "projects": [p]} for n, p in dependencies],
    }


SHOP_TEST = task(
    "//apps/shop:test",
    "custom:shop",
    ("//apps/shop/api:test", "cargo:shop-api"),
    ("//apps/shop/web:test", "node:@mono/shop-web"),
)
GO_CLI_TEST = task(
    "//apps/go-cli:test",
    "go:github.com/CallumKerson/monorepo-ci-lab/apps/go-cli",
    ("//apps/go-cli:lint", "go:github.com/CallumKerson/monorepo-ci-lab/apps/go-cli"),
)


def test_a_projects_cache_key_never_prefixes_a_nested_projects() -> None:
    shop, web = ci_plan.cache_segment("apps/shop"), ci_plan.cache_segment("apps/shop/web")
    assert (shop, web) == ("apps:shop", "apps:shop:web")
    assert not f"mise-tasks-{web}/".startswith(f"mise-tasks-{shop}/")


def test_ecosystems_come_from_every_project_the_job_runs_tasks_in() -> None:
    assert ci_plan.ecosystems_of(SHOP_TEST) == "cargo-custom-node"


def test_one_job_per_project_with_its_ecosystems() -> None:
    assert ci_plan.plan([SHOP_TEST, GO_CLI_TEST]) == {
        "include": [
            {
                "project": "apps/go-cli",
                "project-key": "apps:go-cli",
                "task": "//apps/go-cli:test",
                "ecosystems": "go",
            },
            {
                "project": "apps/shop",
                "project-key": "apps:shop",
                "task": "//apps/shop:test",
                "ecosystems": "cargo-custom-node",
            },
        ]
    }


def test_nothing_selected_means_an_empty_matrix() -> None:
    assert ci_plan.plan([]) == {"include": []}


def test_a_task_another_job_runs_gets_no_job_of_its_own() -> None:
    # An app group's test depends on its components' tests, so a change in
    # one component selects both; the group's job runs the component's test.
    tasks = [
        task("//apps/shop/api:test", "cargo:shop-api", ("//apps/shop/api:lint", "cargo:shop-api")),
        task(
            "//apps/shop:test",
            "custom:shop",
            ("//apps/shop/api:lint", "cargo:shop-api"),
            ("//apps/shop/api:test", "cargo:shop-api"),
            ("//apps/shop/web:test", "node:@mono/shop-web"),
        ),
        task("//apps/rs-cli:test", "cargo:rs-cli", ("//apps/rs-cli:lint", "cargo:rs-cli")),
    ]
    assert [job["task"] for job in ci_plan.plan(tasks)["include"]] == [
        "//apps/rs-cli:test",
        "//apps/shop:test",
    ]


def test_jobs_save_the_task_cache_only_when_the_run_saves_caches() -> None:
    def modes(save_cache: str | None, task_cache: str | None = "on") -> list[str]:
        return [ci_plan.task_cache_mode(e, save_cache, task_cache) for e in ("go", "cargo-custom")]

    assert modes(None) == modes("false") == ["read-only", "read-only"]
    # Rust compiles on main, so rust-cache saves a warm target/.
    assert modes("true") == modes("true", None) == ["read-write", "write-only"]
    assert modes("true", "off") == ["off", "off"]


def test_a_workspace_project_without_a_test_task_is_reported() -> None:
    # services/py-billing is in the uv workspace, but no config root glob
    # matches it, so mise loads none of its tasks and CI would never test it.
    graph = {
        "projects": [
            {"id": "uv:py-common", "root": "libs/py-common"},
            {"id": "uv:py-billing", "root": "services/py-billing"},
            {"id": "custom:root-tsconfig", "root": "tsconfig.base.json"},
        ]
    }
    tasks = ["//libs/py-common:test", "//libs/py-common:typecheck"]
    assert ci_plan.untested_projects(graph, tasks) == ["uv:py-billing"]


def test_the_log_says_why_each_project_is_affected() -> None:
    projects = [
        {
            "id": "uv:py-cli",
            "root": "apps/py-cli",
            "reasons": [
                {"type": "global-path", "path": ".config/mise.toml"},
                {"type": "dependent", "dependency": "uv:py-common"},
            ],
        }
    ]
    assert ci_plan.explain(projects) == (
        "uv:py-cli: global-path .config/mise.toml, dependent uv:py-common\n"
    )


def git_repo(tmp_path, monkeypatch, *paths: str) -> list[str]:
    """A repository in `tmp_path` with one commit adding `paths`; its git command."""
    monkeypatch.chdir(tmp_path)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@invalid"]
    subprocess.run([*git[:1], "init", "-q", "-b", "main"], check=True)
    for path in paths:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("print('a long enough line to detect')\n")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "First"], check=True)
    return git


def test_a_full_run_compares_revisions_that_add_every_file(tmp_path, monkeypatch) -> None:
    git_repo(tmp_path, monkeypatch, "README.md", "apps/a/main.go")

    base, head = ci_plan.full_run_revisions("HEAD")

    # The three-dot form `--affected` uses: from their merge base.
    diff = ci_plan.run("git", "diff", "--name-only", f"{base}...{head}")
    assert diff.split() == ["README.md", "apps/a/main.go"]


def test_a_pull_request_compares_with_its_merge_base(tmp_path, monkeypatch) -> None:
    git = git_repo(tmp_path, monkeypatch, "a.py")
    first = ci_plan.run("git", "rev-parse", "HEAD").strip()
    subprocess.run([*git, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "Change"], check=True)
    env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "main"}
    assert ci_plan.ci_revisions(env) == (first, "")
    assert ci_plan.ci_revisions(env | {"FULL": "true"}) == ("", "")


def test_a_pull_request_without_a_merge_base_is_a_full_run(tmp_path, monkeypatch, capsys) -> None:
    git_repo(tmp_path, monkeypatch, "a.py")
    env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "gone"}
    assert ci_plan.ci_revisions(env) == ("", "")
    assert "no merge base with origin/gone: a full run." in capsys.readouterr().err


def test_a_push_is_a_full_run_that_knows_the_commit_before_it(tmp_path) -> None:
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"before": "abc"}))
    env = {"GITHUB_EVENT_NAME": "push", "GITHUB_EVENT_PATH": str(event)}
    assert ci_plan.ci_revisions(env) == ("", "abc")


def test_other_events_and_local_runs_are_full_runs() -> None:
    assert ci_plan.ci_revisions({"GITHUB_EVENT_NAME": "schedule"}) == ("", "")
    assert ci_plan.ci_revisions({}) == ("", "")


def languages(files: list[str]) -> list[str]:
    return [e["language"] for e in ci_plan.codeql_languages(files)["include"]]


def test_codeql_scans_the_languages_of_the_changed_source_files() -> None:
    assert languages(["apps/py-cli/main.py"]) == ["python"]
    assert languages(["apps/ts-cli/src/cli.ts", "apps/web-ui/src/App.tsx"]) == [
        "javascript-typescript"
    ]
    assert languages(["a.jsx", "b.cjs", "c.mts", "d.cts"]) == ["javascript-typescript"]
    assert languages(["stubs/x.pyi"]) == ["python"]
    assert languages(["libs/rs-core/src/lib.rs", "apps/go-cli/main.go"]) == ["go", "rust"]


def test_codeql_scans_source_files_outside_every_project() -> None:
    assert languages([".github/scripts/ci_plan.py"]) == ["python"]


def test_codeql_scans_nothing_for_manifests_config_or_lockfiles() -> None:
    # #270 bumped uv_build in each pyproject.toml; the code was the same.
    assert languages(["apps/py-cli/pyproject.toml", "toolsets/python.toml"]) == []
    assert languages([".config/mise.toml", "Cargo.lock", "uv.lock", "docs/REPORT.md"]) == []


def test_codeql_scans_actions_when_a_workflow_or_action_changes() -> None:
    assert languages([".github/workflows/scenarios.yaml"]) == ["actions"]
    assert languages([".github/actions/restore-caches/action.yaml"]) == ["actions"]
    assert languages([".github/workflows/ci.yaml", "apps/go-cli/main.go"]) == ["actions", "go"]


def test_a_deployment_changes_only_through_its_deployment_toml() -> None:
    assert ci_plan.changes_deployment(["docs/x.md", "environments/staging/shop/deployment.toml"])
    assert not ci_plan.changes_deployment(["environments/staging/shop/fnox.toml"])
    assert not ci_plan.changes_deployment(["environments/environments.toml"])
    assert not ci_plan.changes_deployment(["x/environments/staging/shop/deployment.toml"])


def test_only_go_builds() -> None:
    include = ci_plan.codeql_languages(["x/main.go", "x/main.py"])["include"]
    assert include == [
        {"language": "go", "build-mode": "autobuild"},
        {"language": "python", "build-mode": "none"},
    ]


PLAN = ("empty", "everything")


def test_codeql_follows_the_plan_without_a_changes_base() -> None:
    assert ci_plan.codeql_revisions(PLAN, "HEAD", "") == PLAN


def test_a_push_scans_the_languages_its_own_changes_affect(monkeypatch) -> None:
    monkeypatch.setattr(ci_plan, "is_commit", lambda rev: rev == "before")
    assert ci_plan.codeql_revisions(PLAN, "HEAD", "before") == ("before", "HEAD")


def test_a_push_without_a_usable_previous_commit_scans_everything(monkeypatch) -> None:
    # A new branch's push has an all-zero `before`; a force push's may not be
    # in the clone.
    monkeypatch.setattr(ci_plan, "is_commit", lambda rev: False)
    for before in ("0" * 40, "gone"):
        assert ci_plan.codeql_revisions(PLAN, "HEAD", before) == PLAN


def test_changed_files_lists_both_sides_of_a_rename(tmp_path, monkeypatch) -> None:
    git = git_repo(tmp_path, monkeypatch, "a/x.py")
    subprocess.run([*git, "mv", "a", "b"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "Move"], check=True)
    assert ci_plan.changed_files("HEAD~1", "HEAD") == ["a/x.py", "b/x.py"]
    assert ci_plan.is_commit("HEAD~1")
    assert not ci_plan.is_commit("0" * 40)


def test_test_jobs_leave_out_the_lint_only_tools(tmp_path) -> None:
    lint = tmp_path / "lint.toml"
    lint.write_text('[tools]\nruff = "1"\n"aqua:owenlamont/ryl" = { version = "2", lazy = true }\n')
    assert ci_plan.lint_tools(str(lint)) == "ruff,aqua:owenlamont/ryl"


def plan_outputs(
    tmp_path, monkeypatch, files: tuple[str, ...] = ("apps/go-cli/main.go",), **env: str
) -> dict[str, str]:
    """`main`'s `GITHUB_OUTPUT` lines for a fixed selection and changed `files`,
    with `env` set."""
    for name in ("GITHUB_EVENT_NAME", "FULL", "SAVE_CACHE", "TASK_CACHE"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    out = tmp_path / "output"
    out.unlink(missing_ok=True)
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    graph_or_tasks = lambda *args: '{"projects": []}' if "graph" in args else "[]"  # noqa: E731
    monkeypatch.setattr(ci_plan, "mise", graph_or_tasks)
    selected = {"projects": [], "tasks": [SHOP_TEST, GO_CLI_TEST]}
    monkeypatch.setattr(ci_plan, "affected", lambda base, head: selected)
    monkeypatch.setattr(ci_plan, "changed_files", lambda base, head: list(files))
    monkeypatch.setattr(ci_plan, "ci_revisions", lambda env: ("", ""))
    assert ci_plan.main(["--base", "abc", "--head", "def"]) == 0
    return dict(line.split("=", 1) for line in out.read_text().splitlines())


def test_main_writes_each_jobs_task_cache_mode_and_the_tools_to_leave_out(
    tmp_path, monkeypatch
) -> None:
    outputs = plan_outputs(tmp_path, monkeypatch, SAVE_CACHE="true")
    modes = {j["task"]: j["task-cache"] for j in json.loads(outputs["matrix"])["include"]}
    assert modes == {"//apps/go-cli:test": "read-write", "//apps/shop:test": "write-only"}
    assert outputs["base"] == "abc"
    assert outputs["disable_tools"] == ci_plan.lint_tools() != ""

    outputs = plan_outputs(tmp_path, monkeypatch, SAVE_CACHE="true", TASK_CACHE="off")
    assert {j["task-cache"] for j in json.loads(outputs["matrix"])["include"]} == {"off"}


def test_main_previews_a_pull_request_that_changes_a_deployment(tmp_path, monkeypatch) -> None:
    def preview(event: str, *files: str) -> str:
        return plan_outputs(tmp_path, monkeypatch, files, GITHUB_EVENT_NAME=event)["preview"]

    pin = "environments/staging/shop/deployment.toml"
    assert preview("pull_request", pin) == "true"
    assert preview("pull_request", "apps/go-cli/main.go") == "false"
    # Deploy pull requests preview; a push to main deploys instead.
    assert preview("push", pin) == "false"
