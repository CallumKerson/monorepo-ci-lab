import subprocess

import ci_plan


def task(name: str, project: str, *dependencies: tuple[str, str]) -> dict:
    """A task entry as `mise run --affected-json` prints it."""
    return {
        "name": name,
        "projects": [project],
        "dependencies": [{"name": n, "projects": [p]} for n, p in dependencies],
    }


PULUMI_TEST = task(
    "//infra/pulumi-py:test",
    "uv:pulumi-py",
    ("//infra/pulumi-py:typecheck", "uv:pulumi-py"),
    ("//apps/ts-lambda:typecheck", "node:@mono/ts-lambda"),
)
GO_CLI_TEST = task(
    "//apps/go-cli:test",
    "go:github.com/CallumKerson/monorepo-ci-lab/apps/go-cli",
    ("//apps/go-cli:lint", "go:github.com/CallumKerson/monorepo-ci-lab/apps/go-cli"),
)


def test_ecosystems_come_from_every_project_the_job_runs_tasks_in() -> None:
    assert ci_plan.ecosystems_of(PULUMI_TEST) == "node-uv"


def test_one_job_per_project_with_its_ecosystems() -> None:
    assert ci_plan.plan([PULUMI_TEST, GO_CLI_TEST]) == {
        "include": [
            {"project": "apps/go-cli", "task": "//apps/go-cli:test", "ecosystems": "go"},
            {
                "project": "infra/pulumi-py",
                "task": "//infra/pulumi-py:test",
                "ecosystems": "node-uv",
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
    assert ci_plan.plan(tasks) == {
        "include": [
            {"project": "apps/rs-cli", "task": "//apps/rs-cli:test", "ecosystems": "cargo"},
            {"project": "apps/shop", "task": "//apps/shop:test", "ecosystems": "cargo-custom-node"},
        ]
    }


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


def test_a_full_run_compares_revisions_that_add_every_file(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@invalid"]
    subprocess.run([*git[:1], "init", "-q"], check=True)
    for path in ("README.md", "apps/a/main.go"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("x\n")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "First"], check=True)

    base, head = ci_plan.full_run_revisions("HEAD")

    # The three-dot form `--affected` uses: from their merge base.
    diff = ci_plan.run("git", "diff", "--name-only", f"{base}...{head}")
    assert diff.split() == ["README.md", "apps/a/main.go"]
