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
            {"project": "apps/go-cli", "task": "//apps/go-cli:test", "ecosystems": "go"},
            {
                "project": "apps/shop",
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


def project(root: str) -> dict:
    """A project entry as `--affected-json` prints it."""
    return {"id": f"custom:{root}", "root": root, "reasons": [{"type": "dependent"}]}


TOOLS = {
    "apps/py-cli": {"python", "uv", "ty"},
    "apps/ts-cli": {"node", "pnpm", "go"},
    "apps/go-cli": {"go"},
    "apps/shop/api": {"rust"},
}
# Every project above is affected, as a change outside every project makes it.
EVERY = [project(root) for root in TOOLS]


def languages(files: list[str], projects: list[dict] = EVERY) -> list[str]:
    include = ci_plan.codeql_languages(projects, files, lambda root: TOOLS.get(root, set()))
    return [e["language"] for e in include["include"]]


def test_codeql_scans_the_toolchains_of_the_projects_whose_code_changed() -> None:
    assert languages(["apps/py-cli/main.py"]) == ["python"]
    assert languages(["apps/ts-cli/src/cli.ts"]) == ["go", "javascript-typescript"]


def test_codeql_scans_nothing_when_no_project_is_affected() -> None:
    assert languages([], []) == []
    assert languages(["apps/py-cli/main.py"], []) == []


def test_codeql_ignores_projects_only_affected_through_others() -> None:
    # A dependent's own code didn't change, and the changed project's scan
    # covers the new code.
    assert languages(["apps/shop/api/src/main.rs"]) == ["rust"]


def test_a_project_root_is_a_directory_not_a_prefix() -> None:
    assert languages(["apps/py-cli-two/main.py"]) == []


def test_codeql_scans_nothing_for_a_root_config_change() -> None:
    assert languages([".config/mise.toml"]) == []
    assert languages(["toolsets/python.toml"]) == []


def test_codeql_scans_nothing_for_a_lockfile_only_change() -> None:
    # The dependency audits cover a dependency change; the code is the same.
    assert languages(["Cargo.lock", "uv.lock"]) == []


def test_codeql_scans_only_actions_when_only_a_workflow_changes() -> None:
    # A workflow is outside every project, so it affects all of them.
    assert languages([".github/workflows/scenarios.yaml"]) == ["actions"]
    assert languages([".github/actions/restore-caches/action.yaml"]) == ["actions"]


def test_codeql_scans_actions_with_the_changed_code() -> None:
    # mise reports no `changed-path` for go-cli here, as ci.yaml is outside
    # every project, so the planner reads the changed files itself.
    assert languages([".github/workflows/ci.yaml", "apps/go-cli/main.go"]) == ["actions", "go"]


def test_codeql_entries_carry_their_build_mode_and_any_toolchain_it_needs() -> None:
    include = ci_plan.codeql_languages([project("x")], ["x/main.go"], lambda root: {"go", "python"})
    assert include["include"] == [
        {"language": "go", "build-mode": "autobuild", "toolchain": "go"},
        {"language": "python", "build-mode": "none"},
    ]
    workflow = ci_plan.codeql_languages(
        [project("x")], [".github/workflows/ci.yaml"], lambda root: set()
    )
    assert workflow["include"] == [{"language": "actions", "build-mode": "none"}]


def test_codeql_reads_only_the_changed_projects_tools() -> None:
    read = []

    def tools(root: str) -> set[str]:
        read.append(root)
        return TOOLS[root]

    ci_plan.codeql_languages(EVERY, ["apps/py-cli/x.py"], tools)
    assert read == ["apps/py-cli"]


def test_a_full_run_scans_every_language() -> None:
    # A full run adds every file.
    files = [f"{root}/x" for root in TOOLS] + [".github/workflows/ci.yaml"]
    assert languages(files) == list(ci_plan.CODEQL)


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
    monkeypatch.chdir(tmp_path)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@invalid"]
    subprocess.run([*git[:1], "init", "-q"], check=True)
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.py").write_text("print('a long enough line to detect')\n")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "First"], check=True)
    subprocess.run([*git, "mv", "a", "b"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "Move"], check=True)
    assert ci_plan.changed_files("HEAD~1", "HEAD") == ["a/x.py", "b/x.py"]
    assert ci_plan.is_commit("HEAD~1")
    assert not ci_plan.is_commit("0" * 40)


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
