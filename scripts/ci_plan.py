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
group's components, see plan()).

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
import re
import subprocess
import sys
from collections.abc import Iterable, Mapping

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


# --- I/O ----------------------------------------------------------------------


def mise(*args: str) -> str:
    result = subprocess.run(["mise", *args], capture_output=True, text=True)
    if result.returncode != 0:
        sys.stderr.write(result.stdout + result.stderr)
        raise SystemExit(f"mise {' '.join(args)} failed")
    return result.stdout + result.stderr


def selected_tasks(base: str, head: str) -> list[str]:
    if not base:
        return sorted(
            t["name"]
            for t in json.loads(mise("tasks", "ls", "--all", "--json"))
            if t["name"].endswith(":test") and t["name"].startswith("//")
        )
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

    roots = project_roots(json.loads(mise("tasks", "graph", "--json")))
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
