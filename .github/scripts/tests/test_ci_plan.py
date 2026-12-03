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


def project(root: str, *paths: str) -> dict:
    """A project entry as `--affected-json` prints it, changed through PATHS."""
    reasons = [{"type": "global-path", "path": path} for path in paths]
    return {"id": f"custom:{root}", "root": root, "reasons": reasons or [{"type": "dependent"}]}


def languages(projects: list[dict], tools: set[str]) -> list[str]:
    return [e["language"] for e in ci_plan.codeql_languages(projects, tools)["include"]]


def test_codeql_scans_the_languages_of_the_affected_projects_toolchains() -> None:
    assert languages([project("apps/py-cli")], {"python", "uv", "ty"}) == ["python"]
    assert languages([project("apps/ts-cli")], {"node", "pnpm", "go"}) == [
        "go",
        "javascript-typescript",
    ]


def test_codeql_scans_nothing_when_no_project_is_affected() -> None:
    assert languages([], set()) == []


def test_codeql_scans_actions_when_a_workflow_or_action_changes() -> None:
    changed = [project("apps/py-cli", ".github/workflows/ci.yaml")]
    assert languages(changed, {"python"}) == ["actions", "python"]
    changed = [project("apps/py-cli", ".github/actions/restore-caches/action.yaml")]
    assert languages(changed, set()) == ["actions"]
    assert languages([project("apps/py-cli", ".config/mise.toml")], set()) == []


def test_codeql_entries_carry_their_build_mode() -> None:
    assert ci_plan.codeql_languages([project("x")], {"go", "python"})["include"] == [
        {"language": "go", "build-mode": "autobuild"},
        {"language": "python", "build-mode": "none"},
    ]


def test_project_tools_are_only_the_projects_own(tmp_path, monkeypatch) -> None:
    root = tmp_path / "apps" / "py-cli"
    root.mkdir(parents=True)
    configs = [
        {"path": str(root / ".config" / "mise.toml"), "tools": ["python", "uv"]},
        {"path": str(tmp_path / ".config" / "mise.toml"), "tools": ["oxlint"]},
        {"path": ".config/mise/config.toml", "tools": ["node"]},  # a global config
    ]
    monkeypatch.setattr(ci_plan, "mise", lambda *args: json.dumps(configs))
    monkeypatch.setattr(ci_plan, "run", lambda *args: f"{tmp_path}\n")
    assert ci_plan.project_tools("apps/py-cli") == {"python", "uv"}


def test_a_project_rooted_at_a_file_has_no_tools(tmp_path, monkeypatch) -> None:
    (tmp_path / "tsconfig.base.json").write_text("{}")
    monkeypatch.setattr(ci_plan, "run", lambda *args: f"{tmp_path}\n")
    assert ci_plan.project_tools("tsconfig.base.json") == set()
