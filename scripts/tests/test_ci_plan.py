import ci_plan

ROOTS = {
    "apps/py-cli": "uv:py-cli",
    "infra/pulumi-py": "uv:pulumi-py",
    "apps/ts-lambda": "node:@mono/ts-lambda",
    "apps/go-cli": "go:example.com/mono/apps/go-cli",
    "apps/rs-cli": "cargo:rs-cli",
}

DRY_RUN = """\
mise [dry-run] Would install dependency: //infra/pulumi-py:uv (missing .venv)
[//apps/ts-lambda:typecheck] $ tsrs -p tsconfig.json
[//apps/ts-lambda:typecheck] Finished in 283µs
[//infra/pulumi-py:typecheck] $ ty check src tests
[//infra/pulumi-py:test] $ uv run --frozen --no-sync pytest
"""


def test_closure_from_dry_run_lists_each_task_once() -> None:
    assert ci_plan.closure_from_dry_run(DRY_RUN) == [
        "//apps/ts-lambda:typecheck",
        "//infra/pulumi-py:test",
        "//infra/pulumi-py:typecheck",
    ]


def test_ecosystem_comes_from_the_owning_project() -> None:
    assert ci_plan.ecosystem_of("//apps/ts-lambda:test", ROOTS) == "node"


def test_cross_language_closure_adds_tools() -> None:
    groups = ci_plan.group_tasks(["//infra/pulumi-py:test"], ROOTS, "matrix")
    closures = {"uv": ci_plan.closure_from_dry_run(DRY_RUN)}
    assert ci_plan.plan(groups, closures, ROOTS)["matrix"]["include"] == [
        {
            "group": "uv",
            "tasks": "//infra/pulumi-py:test",
            "tools": "node pnpm oxlint python uv ty",
            "ecosystems": "node uv",
        }
    ]


def test_matrix_groups_by_ecosystem() -> None:
    tasks = ["//apps/rs-cli:test", "//apps/go-cli:test"]
    assert ci_plan.group_tasks(tasks, ROOTS, "matrix") == {
        "cargo": ["//apps/rs-cli:test"],
        "go": ["//apps/go-cli:test"],
    }


def test_single_topology_is_one_group() -> None:
    tasks = ["//apps/go-cli:test", "//apps/rs-cli:test"]
    assert list(ci_plan.group_tasks(tasks, ROOTS, "single")) == ["all"]


def test_auto_fans_out_only_for_large_selections() -> None:
    small = ["//apps/go-cli:test", "//apps/rs-cli:test"]
    assert list(ci_plan.group_tasks(small, ROOTS, "auto")) == ["all"]


def test_plan_lists_the_union_of_tools() -> None:
    groups = {"all": ["//apps/go-cli:test", "//apps/rs-cli:test"]}
    plan = ci_plan.plan(groups, {"all": groups["all"]}, ROOTS)
    assert plan["tools"] == "rust cargo-nextest go golangci-lint"


def test_nothing_selected_means_no_tier2() -> None:
    assert ci_plan.plan({}, {}, ROOTS) == {"tier2": "false", "matrix": {"include": []}, "tools": ""}


def test_run_args_separate_tasks() -> None:
    assert ci_plan.run_args(["//a:test", "//b:test"]) == ["//a:test", ":::", "//b:test"]


def test_closure_ignores_colour_codes() -> None:
    coloured = "\x1b[36m[//apps/ts-lambda:typecheck]\x1b[0m $ tsrs -p tsconfig.json\n"
    assert ci_plan.closure_from_dry_run(coloured) == ["//apps/ts-lambda:typecheck"]


def test_plan_lists_closure_ecosystems_for_cache_restore() -> None:
    groups = {"uv": ["//infra/pulumi-py:test"]}
    closures = {"uv": ["//infra/pulumi-py:test", "//apps/ts-lambda:typecheck"]}
    plan = ci_plan.plan(groups, closures, ROOTS)
    assert plan["matrix"]["include"][0]["ecosystems"] == "node uv"
