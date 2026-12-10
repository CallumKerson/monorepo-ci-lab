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


def test_ecosystems_come_from_every_project_the_job_runs_tasks_in() -> None:
    assert ci_plan.ecosystems_of(SHOP_TEST) == "cargo-custom-node"


def test_one_job_per_project_with_its_ecosystems() -> None:
    assert ci_plan.plan([SHOP_TEST, GO_CLI_TEST]) == {
        "include": [
            {
                "project": "apps/go-cli",
                "task": "//apps/go-cli:test",
                "ecosystems": "go",
                "task-cache": "read-only",
            },
            {
                "project": "apps/shop",
                "task": "//apps/shop:test",
                "ecosystems": "cargo-custom-node",
                "task-cache": "read-only",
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
    def modes(save: bool, task_cache: bool = True) -> list[str]:
        include = ci_plan.plan([SHOP_TEST, GO_CLI_TEST], save, task_cache)["include"]
        return [job["task-cache"] for job in include]

    assert modes(save=False) == ["read-only", "read-only"]
    # Rust compiles on main, so rust-cache saves a warm target/.
    assert modes(save=True) == ["read-write", "write-only"]
    assert modes(save=True, task_cache=False) == ["off", "off"]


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


def test_a_merge_group_compares_with_the_queue_base(tmp_path) -> None:
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"merge_group": {"base_sha": "abc"}}))
    env = {"GITHUB_EVENT_NAME": "merge_group", "GITHUB_EVENT_PATH": str(event)}
    assert ci_plan.ci_revisions(env) == ("abc", "")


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


def test_test_jobs_leave_out_the_lint_only_tools(tmp_path, monkeypatch) -> None:
    git_repo(tmp_path, monkeypatch, "README.md")
    lint = tmp_path / ci_plan.LINT_TOOLS
    lint.parent.mkdir(parents=True)
    lint.write_text('[tools]\nruff = "1"\n"aqua:owenlamont/ryl" = { version = "2", lazy = true }\n')
    assert ci_plan.lint_tools() == "ruff,aqua:owenlamont/ryl"
