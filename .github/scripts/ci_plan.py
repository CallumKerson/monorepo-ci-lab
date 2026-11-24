# /// script
# requires-python = ">=3.14"
# ///
"""Plan a CI run: one tier-2 job per affected project.

mise selects the work (`mise run --affected`); this script only turns that
selection into a GitHub Actions matrix. It never chooses projects itself.

Inputs come from mise, so no project list is maintained here:
- the affected `test` tasks (`mise run --affected --affected-json test`), or
  every `test` task for a full run: one per project;
- each task's closure, including dependencies in other projects, from
  `mise run --dry-run`;
- each project's root and ecosystem, from `mise tasks graph --json`.

A task in another selected task's closure gets no job of its own (an app
group's components, see plan()). The plan fails if a project includes a
toolset it cannot reach in the project graph (see toolset_gaps()), or if a
workspace project has no `test` task (see untested_projects()).

Outputs (written to $GITHUB_OUTPUT when set; the matrix is also printed as
JSON): `any`, "true" when a project is selected, and `matrix`,
{"include": [{"project", "task", "ecosystems"}]}. `project` is the project's
directory and names the job; `ecosystems` lists, joined by "-", every
ecosystem in the task's closure, so the job restores those caches (pulumi-py's
includes node, for ts-lambda's type check). Tools are not planned: `mise run`
installs what each project needs (see toolsets/).

Usage: mise run //scripts:plan -- [--base REV [--head REV]]
"""

import argparse
import json
import os
import posixpath
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]  # .github/scripts/ci_plan.py
ANSI = re.compile(r"\x1b\[[0-9;]*m")
DRY_RUN_TASK = re.compile(r"^\[(//[^\]]*)\] \$ ", re.MULTILINE)


def task_dir(task: str) -> str:
    """`//apps/web-ui:test` -> `apps/web-ui`."""
    return task.removeprefix("//").rsplit(":", 1)[0]


def ecosystem_of(task: str, roots: Mapping[str, str]) -> str:
    """The ecosystem of the project whose root is the task's directory."""
    project = roots.get(task_dir(task))
    if project is None:
        raise ValueError(f"no project owns task {task}")
    return project.split(":", 1)[0]


def project_roots(graph: Mapping) -> dict[str, str]:
    return {p["root"]: p["id"] for p in graph["projects"]}


def closure_from_dry_run(output: str) -> list[str]:
    # CI forces colour (CLICOLOR_FORCE), which wraps the task prefix in codes.
    return sorted(set(DRY_RUN_TASK.findall(ANSI.sub("", output))))


def ecosystems_of(tasks: Iterable[str], roots: Mapping[str, str]) -> str:
    return "-".join(sorted({ecosystem_of(t, roots) for t in tasks}))


def plan(closures: Mapping[str, list[str]], roots: Mapping[str, str]) -> dict:
    """One matrix entry per selected task, keyed by its closure.

    A task that another selected task runs gets no job of its own: an app
    group's `test` depends on its components' tests, so when a component
    changes, the group's job tests it with the rest of the app.
    """
    run_by_others = {dep for task, closure in closures.items() for dep in closure if dep != task}
    include = [
        {"project": task_dir(task), "task": task, "ecosystems": ecosystems_of(closure, roots)}
        for task, closure in sorted(closures.items())
        if task not in run_by_others
    ]
    return {"include": include}


def toolset_gaps(graph: Mapping, includes: Mapping[str, list[str]]) -> list[tuple[str, str]]:
    """Projects that include a toolset file but cannot reach its project.

    A toolset (toolsets/python.toml) is a task-less project, so bumping a tool
    selects the projects that depend on it. mise does not see `include`, so
    each project needs a declared edge to it, directly or through a library.
    `includes` maps a project root to its config's `include` paths, which are
    relative to its .config/ directory.
    """
    by_root = {p["root"]: p["id"] for p in graph["projects"]}
    deps = {p["id"]: p["dependencies"] for p in graph["projects"]}

    def reaches(start: str, goal: str) -> bool:
        seen, todo = set(), [start]
        while todo:
            node = todo.pop()
            if node == goal:
                return True
            if node not in seen:
                seen.add(node)
                todo.extend(deps.get(node, []))
        return False

    gaps = []
    for root, paths in sorted(includes.items()):
        for path in paths:
            toolset = by_root.get(posixpath.normpath(posixpath.join(root, ".config", path)))
            if toolset and not reaches(by_root[root], toolset):
                gaps.append((by_root[root], toolset))
    return gaps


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


def read_includes(graph: Mapping) -> dict[str, list[str]]:
    includes = {}
    for project in graph["projects"]:
        config = REPO / project["root"] / ".config" / "mise.toml"
        if config.is_file():
            includes[project["root"]] = tomllib.loads(config.read_text()).get("include", [])
    return includes


# --- I/O ----------------------------------------------------------------------


def mise(*args: str) -> str:
    result = subprocess.run(["mise", *args], capture_output=True, text=True)
    if result.returncode != 0:
        sys.stderr.write(result.stdout + result.stderr)
        raise SystemExit(f"mise {' '.join(args)} failed")
    return result.stdout + result.stderr


def all_tasks() -> list[str]:
    return [t["name"] for t in json.loads(mise("tasks", "ls", "--all", "--json"))]


def selected_tasks(base: str, head: str) -> list[str]:
    if not base:
        return sorted(t for t in all_tasks() if t.endswith(":test") and t.startswith("//"))
    data = json.loads(
        mise(
            "run",
            "--affected",
            "--affected-base",
            base,
            "--affected-head",
            head,
            "--affected-json",
            "test",
        )
    )
    return sorted(t["name"] for t in data["tasks"])


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--base", default="", help="merge base; omit for a full run")
    parser.add_argument("--head", default="HEAD")
    args = parser.parse_args(argv)

    graph = json.loads(mise("tasks", "graph", "--json"))
    problems = [
        f"{project} includes {toolset}'s file but does not depend on it, so bumping a"
        f" tool there would not select it. Add an edge in .config/mise.toml:\n"
        f'  [monorepo.projects."{project}"]\n  depends_add = ["{toolset}"]'
        for project, toolset in toolset_gaps(graph, read_includes(graph))
    ] + [
        f"{project} has no test task, so CI would never check it. Give it a"
        " .config/mise.toml with a `test` task, and make sure a `config_roots`"
        " glob in .config/mise.toml matches its directory."
        for project in untested_projects(graph, all_tasks())
    ]
    if problems:
        sys.stderr.write("\n".join(problems) + "\n")
        return 1
    roots = project_roots(graph)
    closures = {
        # --no-deps skips [deps] installs, not task dependencies.
        task: closure_from_dry_run(mise("run", "--dry-run", "--no-deps", task)) or [task]
        for task in selected_tasks(args.base, args.head)
    }
    matrix = plan(closures, roots)

    print(json.dumps(matrix, indent=2))
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as f:
            f.write(f"matrix={json.dumps(matrix)}\n")
            f.write(f"any={'true' if matrix['include'] else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
