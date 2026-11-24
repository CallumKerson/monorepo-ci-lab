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


def test_closure_ignores_colour_codes() -> None:
    coloured = "\x1b[36m[//apps/ts-lambda:typecheck]\x1b[0m $ tsrs -p tsconfig.json\n"
    assert ci_plan.closure_from_dry_run(coloured) == ["//apps/ts-lambda:typecheck"]


def test_ecosystem_comes_from_the_owning_project() -> None:
    assert ci_plan.ecosystem_of("//apps/ts-lambda:test", ROOTS) == "node"


def test_one_job_per_project_with_its_closure_ecosystems() -> None:
    closures = {
        "//infra/pulumi-py:test": ci_plan.closure_from_dry_run(DRY_RUN),
        "//apps/go-cli:test": ["//apps/go-cli:lint", "//apps/go-cli:test"],
    }
    assert ci_plan.plan(closures, ROOTS) == {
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
    assert ci_plan.plan({}, ROOTS) == {"include": []}
