# /// script
# requires-python = ">=3.14"
# ///
"""Plan a CI run: one tier-2 job per affected project.

mise selects the work (`mise run --affected`); this script only turns that
selection into a GitHub Actions matrix. It never chooses projects itself.

Inputs come from mise, so no project list is maintained here: the affected
`test` tasks, each with every task it runs and the projects that own them
(`mise run --affected --affected-json test`). A full run asks the same
question with every file changed (see full_run_revisions()).

A task that another selected task runs gets no job of its own (an app group's
components, see plan()). The plan fails if a workspace project has no `test`
task (see untested_projects()).

CodeQL analyses a language at a time, so it gets one job per language: the
languages of the affected projects' toolchains, from each project's own
config (see codeql_languages()).

Outputs (written to $GITHUB_OUTPUT when set; the matrices are also printed as
JSON): `codeql`, {"include": [{"language", "build-mode"}]}, and `codeql_any`;
`any`, "true" when a project is selected, and `matrix`,
{"include": [{"project", "task", "ecosystems"}]}. `project` is the project's
directory and names the job; `ecosystems` lists, joined by "-", the ecosystem
of every project whose tasks the job runs, so the job restores those caches
(an app group's includes each of its components' ecosystems). Tools are not
planned: `mise run` installs what each project needs (see toolsets/).

Usage: mise run //scripts:plan -- [--base REV [--head REV]]
"""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Iterable, Mapping

# `git hash-object -t tree /dev/null`: the same in every repository.
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def task_dir(task: str) -> str:
    """`//apps/web-ui:test` -> `apps/web-ui`."""
    return task.removeprefix("//").rsplit(":", 1)[0]


def ecosystems_of(task: Mapping) -> str:
    """The ecosystems of the projects that own the task and its dependencies."""
    projects = {p for t in [task, *task["dependencies"]] for p in t["projects"]}
    return "-".join(sorted({p.split(":", 1)[0] for p in projects}))


def plan(tasks: Iterable[Mapping]) -> dict:
    """One matrix entry per selected task, from `--affected-json`'s `tasks`.

    A task that another selected task runs gets no job of its own: an app
    group's `test` depends on its components' tests, so when a component
    changes, the group's job tests it with the rest of the app.
    """
    tasks = list(tasks)
    run_by_others = {dep["name"] for task in tasks for dep in task["dependencies"]}
    include = [
        {"project": task_dir(t["name"]), "task": t["name"], "ecosystems": ecosystems_of(t)}
        for t in sorted(tasks, key=lambda t: t["name"])
        if t["name"] not in run_by_others
    ]
    return {"include": include}


# CodeQL language -> (build mode, the tool whose presence in a project's
# config means the project has code in it). Go has no `none` build mode, so
# its job puts the toolset's Go on PATH for autobuild. Actions has no tool:
# a change to a workflow or action selects it.
CODEQL = {
    "actions": ("none", None),
    "go": ("autobuild", "go"),
    "javascript-typescript": ("none", "node"),
    "python": ("none", "python"),
    "rust": ("none", "rust"),
}
WORKFLOWS = (".github/workflows/", ".github/actions/")


def codeql_languages(projects: Iterable[Mapping], tools: set[str]) -> dict:
    """One CodeQL matrix entry per language the affected projects use.

    `projects` are `--affected-json`'s, whose reasons name the changed files
    outside every project; `tools` are the tools the projects' configs pin.
    """
    workflows = any(
        reason.get("path", "").startswith(WORKFLOWS)
        for project in projects
        for reason in project["reasons"]
    )
    return {
        "include": [
            {"language": language, "build-mode": mode}
            for language, (mode, tool) in CODEQL.items()
            if (tool in tools) or (tool is None and workflows)
        ]
    }


def untested_projects(graph: Mapping, tasks: Iterable[str]) -> list[str]:
    """Workspace projects with no `test` task, which CI would never check.

    mise finds a project from its workspace manifest (pyproject.toml,
    package.json, go.work, Cargo.toml) even when no `config_roots` glob loads
    its tasks, and then it has no `test` task for the plan to select. A
    `custom:` project is declared in .config/mise.toml and may have no tasks.
    """
    names = set(tasks)
    return sorted(
        p["id"]
        for p in graph["projects"]
        if not p["id"].startswith("custom:") and f"//{p['root']}:test" not in names
    )


# --- I/O ----------------------------------------------------------------------


def run(*argv: str) -> str:
    result = subprocess.run(argv, capture_output=True, text=True)
    if result.returncode != 0:
        sys.stderr.write(result.stdout + result.stderr)
        raise SystemExit(f"{' '.join(argv)} failed")
    return result.stdout


def mise(*args: str) -> str:
    return run("mise", *args)


def full_run_revisions(head: str) -> tuple[str, str]:
    """A base and head between which every file at `head` was added.

    `--affected` has no "everything" mode, so a full run compares two commits
    made for it: one with an empty tree, and a child of it with `head`'s tree.
    git writes them as unreferenced objects, which it later garbage collects.
    """
    git = ("git", "-c", "user.name=ci-plan", "-c", "user.email=ci-plan@invalid", "commit-tree")
    empty = run(*git, EMPTY_TREE, "-m", "Nothing").strip()
    return empty, run(*git, f"{head}^{{tree}}", "-p", empty, "-m", "Everything").strip()


def affected(base: str, head: str) -> dict:
    """`--affected-json`'s affected projects and `test` tasks."""
    if not base:
        base, head = full_run_revisions(head)
    flags = ("--affected", "--affected-base", base, "--affected-head", head, "--affected-json")
    return json.loads(mise("run", *flags, "test"))


def project_tools(root: str) -> set[str]:
    """The tools a project's own config files pin, `include`d toolsets too.

    `root` is relative to the repository root, as mise gives it. A custom
    project rooted at a file (root-tsconfig) has no config, and its
    dependents are affected with it, so it has no tools.
    """
    top = run("git", "rev-parse", "--show-toplevel").strip()
    directory = os.path.realpath(os.path.join(top, root))
    if not os.path.isdir(directory):
        return set()
    return {
        tool
        for config in json.loads(mise("-C", directory, "config", "ls", "--json"))
        if os.path.realpath(config["path"]).startswith(directory + os.sep)
        for tool in config["tools"]
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--base", default="", help="merge base; omit for a full run")
    parser.add_argument("--head", default="HEAD")
    args = parser.parse_args(argv)

    graph = json.loads(mise("tasks", "graph", "--json"))
    tasks = [t["name"] for t in json.loads(mise("tasks", "ls", "--all", "--json"))]
    if untested := untested_projects(graph, tasks):
        for project in untested:
            sys.stderr.write(
                f"{project} has no test task, so CI would never check it. Give it a"
                " .config/mise.toml with a `test` task, and make sure a `config_roots`"
                " glob in .config/mise.toml matches its directory.\n"
            )
        return 1
    selected = affected(args.base, args.head)
    matrix = plan(selected["tasks"])
    tools = set().union(*(project_tools(p["root"]) for p in selected["projects"]))
    codeql = codeql_languages(selected["projects"], tools)

    print(json.dumps({"matrix": matrix, "codeql": codeql}, indent=2))
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as f:
            f.write(f"matrix={json.dumps(matrix)}\n")
            f.write(f"any={'true' if matrix['include'] else 'false'}\n")
            f.write(f"codeql={json.dumps(codeql)}\n")
            f.write(f"codeql_any={'true' if codeql['include'] else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
