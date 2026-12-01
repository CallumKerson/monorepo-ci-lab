import ci_plan

ROOTS = {
    "apps/py-cli": "uv:py-cli",
    "infra/pulumi-py": "uv:pulumi-py",
    "apps/ts-lambda": "node:@mono/ts-lambda",
    "apps/go-cli": "go:github.com/CallumKerson/monorepo-ci-lab/apps/go-cli",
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


def test_a_task_another_job_runs_gets_no_job_of_its_own() -> None:
    # An app group's test depends on its components' tests, so a change in
    # one component selects both; the group's job runs the component's test.
    roots = {
        **ROOTS,
        "apps/shop": "custom:shop",
        "apps/shop/api": "cargo:shop-api",
        "apps/shop/web": "node:@mono/shop-web",
    }
    closures = {
        "//apps/shop/api:test": ["//apps/shop/api:lint", "//apps/shop/api:test"],
        "//apps/shop:test": [
            "//apps/shop/api:lint",
            "//apps/shop/api:test",
            "//apps/shop/web:test",
            "//apps/shop:test",
        ],
        "//apps/rs-cli:test": ["//apps/rs-cli:lint", "//apps/rs-cli:test"],
    }
    assert ci_plan.plan(closures, roots) == {
        "include": [
            {"project": "apps/rs-cli", "task": "//apps/rs-cli:test", "ecosystems": "cargo"},
            {"project": "apps/shop", "task": "//apps/shop:test", "ecosystems": "cargo-custom-node"},
        ]
    }


GRAPH = {
    "projects": [
        {"id": "custom:toolset-python", "root": "toolsets/python.toml", "dependencies": []},
        {"id": "uv:py-common", "root": "libs/py-common", "dependencies": ["custom:toolset-python"]},
        {"id": "uv:py-cli", "root": "apps/py-cli", "dependencies": ["uv:py-common"]},
        {"id": "uv:py-agent", "root": "apps/py-agent", "dependencies": []},
    ]
}


def test_a_project_reaches_its_toolset_directly_or_through_a_library() -> None:
    includes = {
        "libs/py-common": ["../../../toolsets/python.toml"],
        "apps/py-cli": ["../../../toolsets/python.toml"],
    }
    assert ci_plan.toolset_gaps(GRAPH, includes) == []


def test_a_project_that_cannot_reach_its_toolset_is_reported() -> None:
    includes = {"apps/py-agent": ["../../../toolsets/python.toml"]}
    assert ci_plan.toolset_gaps(GRAPH, includes) == [("uv:py-agent", "custom:toolset-python")]


def test_includes_that_are_not_toolset_projects_are_ignored() -> None:
    assert ci_plan.toolset_gaps(GRAPH, {"apps/py-agent": ["../shared.toml"]}) == []


def test_a_workspace_project_without_a_test_task_is_reported() -> None:
    # services/py-billing is in the uv workspace, but no config root glob
    # matches it, so mise loads none of its tasks and CI would never test it.
    graph = {
        "projects": [
            {"id": "uv:py-common", "root": "libs/py-common"},
            {"id": "uv:py-billing", "root": "services/py-billing"},
            {"id": "custom:docs", "root": "docs"},
        ]
    }
    tasks = ["//libs/py-common:test", "//libs/py-common:typecheck"]
    assert ci_plan.untested_projects(graph, tasks) == ["uv:py-billing"]
