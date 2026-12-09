# /// script
# requires-python = ">=3.14"
# ///
"""Plan a CI run: one tier-2 job per affected project.

mise selects the work (`mise run --affected --affected-json test`); this
script only turns it into GitHub Actions matrices and never chooses projects.
A full run asks with every file changed.

CodeQL gets one job per language: the toolchains of affected projects whose
own files changed, plus Actions when a workflow changed. With
`--changes-base`, a full run picks languages from the push's changes.

Outputs (to $GITHUB_OUTPUT when set): `matrix`, {"include": [{"project",
"task", "ecosystems"}]}, and `any`; `codeql`, {"include": [{"language",
"build-mode", "toolchain"?}]}, and `codeql_any`. `ecosystems` names the
caches the job restores.

Usage: mise run //scripts:plan -- [--base REV [--head REV]] [--changes-base REV]
"""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping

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

    A task another selected task runs gets no job, so an app group gets one.
    """
    tasks = list(tasks)
    run_by_others = {dep["name"] for task in tasks for dep in task["dependencies"]}
    include = [
        {"project": task_dir(t["name"]), "task": t["name"], "ecosystems": ecosystems_of(t)}
        for t in sorted(tasks, key=lambda t: t["name"])
        if t["name"] not in run_by_others
    ]
    return {"include": include}


# CodeQL language -> build mode and the tool marking a project's code in it.
# Actions is selected by workflow changes. Go needs its toolchain: it has no
# `none` build mode.
CODEQL = {
    "actions": ("none", None),
    "go": ("autobuild", "go"),
    "javascript-typescript": ("none", "node"),
    "python": ("none", "python"),
    "rust": ("none", "rust"),
}
WORKFLOWS = (".github/workflows/", ".github/actions/")


def codeql_languages(
    projects: Iterable[Mapping], files: Iterable[str], tools_of: Callable[[str], set[str]]
) -> dict:
    """One CodeQL matrix entry per language whose code the change touches.

    Only affected projects with a changed file inside them count: mise's reasons
    can't tell, as it drops them when a file outside every project changed too.
    """
    files = list(files)
    changed = sorted(
        p["root"] for p in projects if any(f.startswith(p["root"] + "/") for f in files)
    )
    tools = set().union(*(tools_of(root) for root in changed))
    workflows = any(f.startswith(WORKFLOWS) for f in files)
    return {
        "include": [
            {"language": language, "build-mode": mode}
            | ({"toolchain": tool} if tool and mode != "none" else {})
            for language, (mode, tool) in CODEQL.items()
            if (tool in tools) or (tool is None and workflows)
        ]
    }


def untested_projects(graph: Mapping, tasks: Iterable[str]) -> list[str]:
    """Workspace projects with no `test` task, which CI would never check.

    As when a manifest's project matches no `config_roots` glob.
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

    Two unreferenced commits, an empty tree and `head`'s, as `--affected` has no
    "everything" mode.
    """
    git = ("git", "-c", "user.name=ci-plan", "-c", "user.email=ci-plan@invalid", "commit-tree")
    empty = run(*git, EMPTY_TREE, "-m", "Nothing").strip()
    return empty, run(*git, f"{head}^{{tree}}", "-p", empty, "-m", "Everything").strip()


def affected(base: str, head: str) -> dict:
    """`--affected-json`'s affected projects and `test` tasks."""
    flags = ("--affected", "--affected-base", base, "--affected-head", head, "--affected-json")
    return json.loads(mise("run", *flags, "test"))


def changed_files(base: str, head: str) -> list[str]:
    """The files changed from `base` and `head`'s merge base, as mise reads them."""
    return run("git", "diff", "--name-only", "--no-renames", f"{base}...{head}").split()


def is_commit(rev: str) -> bool:
    """Whether `rev` names a commit in the clone (an all-zero SHA doesn't)."""
    check = ("git", "cat-file", "-e", f"{rev}^{{commit}}")
    return subprocess.run(check, capture_output=True).returncode == 0


def codeql_revisions(revisions: tuple[str, str], head: str, changes_base: str) -> tuple[str, str]:
    """The revisions whose changes choose CodeQL's languages.

    `changes_base`, the commit before a push, when usable; otherwise `revisions`.
    """
    if not changes_base:
        return revisions
    if not is_commit(changes_base):
        sys.stderr.write(f"{changes_base!r} is not a commit here: CodeQL scans everything.\n")
        return revisions
    return changes_base, head


def project_tools(root: str) -> set[str]:
    """The tools a project's own config files pin, `include`d toolsets too.

    A project rooted at a file has none.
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
    parser.add_argument(
        "--changes-base",
        default="",
        help="on a full run, choose CodeQL's languages from the changes since this revision",
    )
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
    full = not args.base
    revisions = full_run_revisions(args.head) if full else (args.base, args.head)
    selected = affected(*revisions)
    matrix = plan(selected["tasks"])
    changes = codeql_revisions(revisions, args.head, args.changes_base if full else "")
    codeql = codeql_languages(selected["projects"], changed_files(*changes), project_tools)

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
