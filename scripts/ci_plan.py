# /// script
# requires-python = ">=3.14"
# ///
"""Plan a CI run: which tier-2 tasks run, grouped into jobs, and which tools each needs.

mise selects the work (`mise run --affected`); this script only turns that
selection into a GitHub Actions matrix. It never chooses projects itself.

Inputs come from mise, so no project list is maintained here:
- the affected tasks (`mise run --affected --affected-json test`), or every
  `test` task for a full run;
- the full task closure, including dependencies in other projects, from
  `mise run --dry-run`;
- each project's root and ecosystem, from `mise tasks graph --json`.

Outputs (written to $GITHUB_OUTPUT when set, and printed as JSON):
- `tier2`: "true" when any tier-2 task runs;
- `matrix`: {"include": [{"group", "tools", "ecosystems", "tasks"}]}, one entry per group;
  `tasks` is ready for `mise run` (names separated by `:::`);
- `tools`: every tool the tier-2 tasks need, space separated (single job).

Usage: uv run scripts/ci_plan.py --base REV [--head REV] [--full] [--topology matrix|single|auto]
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterable, Mapping

# Tools each ecosystem's tasks need, by mise project ID prefix. The pins
# themselves live in the root mise.toml.
ECOSYSTEM_TOOLS: Mapping[str, tuple[str, ...]] = {
    "uv": ("python", "uv", "ty"),
    "node": ("node", "pnpm", "oxlint"),
    "go": ("go", "golangci-lint"),
    "cargo": ("rust", "cargo-nextest"),
    "custom": ("python", "uv"),  # scripts/
}

# Fan out to one job per ecosystem only above this many tasks; below it, one
# job is cheaper than the extra runner start-ups (see docs/REPORT.md).
AUTO_FANOUT_MIN_TASKS = 8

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


def run_args(tasks: Iterable[str]) -> list[str]:
    """`mise run` arguments for several tasks: without `:::` the later names
    would be passed to the first task as its arguments."""
    args: list[str] = []
    for task in tasks:
        args += [":::", task] if args else [task]
    return args


def closure_from_dry_run(output: str) -> list[str]:
    # CI forces colour (CLICOLOR_FORCE), which wraps the task prefix in codes.
    return sorted(set(DRY_RUN_TASK.findall(ANSI.sub("", output))))


def ecosystems_of(tasks: Iterable[str], roots: Mapping[str, str]) -> list[str]:
    return sorted({ecosystem_of(t, roots) for t in tasks})


def tools_for(tasks: Iterable[str], roots: Mapping[str, str]) -> list[str]:
    return [tool for eco in ecosystems_of(tasks, roots) for tool in ECOSYSTEM_TOOLS.get(eco, ())]


def group_tasks(
    selected: Iterable[str], roots: Mapping[str, str], topology: str
) -> dict[str, list[str]]:
    """One group per ecosystem (matrix), or one group overall (single)."""
    selected = sorted(selected)
    if topology == "auto":
        topology = "matrix" if len(selected) >= AUTO_FANOUT_MIN_TASKS else "single"
    groups: dict[str, list[str]] = {}
    for task in selected:
        key = ecosystem_of(task, roots) if topology == "matrix" else "all"
        groups.setdefault(key, []).append(task)
    return dict(sorted(groups.items()))


def plan(
    groups: Mapping[str, list[str]], closures: Mapping[str, list[str]], roots: Mapping[str, str]
) -> dict:
    """The matrix: each group's tasks, and the tools and ecosystems its whole closure needs.

    Main saves the task cache per ecosystem group, so a job restores the cache
    of every ecosystem in its closure, whatever the topology.

    A Python group whose tasks depend on a TypeScript task (pulumi-py on
    ts-lambda) therefore also installs Node.
    """
    include = [
        {
            "group": group,
            "tasks": " ".join(run_args(tasks)),
            "tools": " ".join(tools_for(closures[group], roots)),
            "ecosystems": " ".join(ecosystems_of(closures[group], roots)),
        }
        for group, tasks in groups.items()
    ]
    all_tools = dict.fromkeys(t for g in include for t in g["tools"].split())
    return {
        "tier2": "true" if include else "false",
        "matrix": {"include": include},
        "tools": " ".join(all_tools),
    }


# --- I/O ----------------------------------------------------------------------


def mise(*args: str) -> str:
    result = subprocess.run(["mise", *args], capture_output=True, text=True)
    if result.returncode != 0:
        sys.stderr.write(result.stdout + result.stderr)
        raise SystemExit(f"mise {' '.join(args)} failed")
    return result.stdout + result.stderr


def selected_tasks(base: str, head: str, full: bool) -> list[str]:
    if full:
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
    parser.add_argument("--base", default="")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--full", action="store_true", help="run every test task")
    parser.add_argument("--topology", default="auto", choices=["auto", "matrix", "single"])
    args = parser.parse_args(argv)

    full = args.full or not args.base
    # A full run saves the task cache, one entry per ecosystem; PR jobs of any
    # shape restore those entries, so full runs always fan out by ecosystem.
    topology = "matrix" if full else args.topology
    roots = project_roots(json.loads(mise("tasks", "graph", "--json")))
    selected = selected_tasks(args.base, args.head, full)
    groups = group_tasks(selected, roots, topology)
    closures = {
        group: closure_from_dry_run(mise("run", "--dry-run", "--no-deps", *run_args(tasks)))
        or tasks
        for group, tasks in groups.items()
    }
    result = plan(groups, closures, roots)

    print(json.dumps(result, indent=2))
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as f:
            f.write(f"tier2={result['tier2']}\n")
            f.write(f"matrix={json.dumps(result['matrix'])}\n")
            f.write(f"tools={result['tools']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
