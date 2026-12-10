# /// script
# requires-python = ">=3.14"
# ///
"""Plan a CI run: one tier-2 job per affected project.

mise selects the work (`mise run --affected --affected-json test`); this
script only turns it into GitHub Actions matrices and never chooses projects.
In Actions it finds the base itself: the merge base on a pull request, and
none, a full run, otherwise or when `FULL` is "true". A full run asks with
every file changed.

CodeQL gets one job per language whose source files changed, by extension,
plus Actions when a workflow or action changed. A full run with
`--changes-base` (a push's `before`, in Actions) picks languages from the
push's changes.

`preview` is "true" on a pull request that changes a Deployment's
`deployment.toml`, so CI previews it.

Each test job restores its `ecosystems`' caches and its own task cache,
keyed by `project-key`, and runs with its `task-cache` mode, from
`SAVE_CACHE` and `TASK_CACHE`. Outputs go to $GITHUB_OUTPUT when it is set.

Usage: mise run //scripts:plan -- [--base REV [--head REV]] [--changes-base REV]

`--base` defaults to the Actions event's base, and is none, a full run,
outside Actions or when `FULL` is "true".
"""

import argparse
import json
import os
import subprocess
import sys
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import PurePosixPath

# `git hash-object -t tree /dev/null`: the same in every repository.
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
LINT_TOOLS = os.path.join(os.path.dirname(__file__), "../../.config/mise/conf.d/lint.toml")


def task_dir(task: str) -> str:
    """`//apps/web-ui:test` -> `apps/web-ui`."""
    return task.removeprefix("//").rsplit(":", 1)[0]


def cache_segment(project: str) -> str:
    """`apps/shop/web` -> `apps:shop:web`: one cache key segment, so no
    project's key prefix starts another's. A project's path has no `:`, which
    ends it in a task name."""
    return project.replace("/", ":")


def ecosystems_of(task: Mapping) -> str:
    """The ecosystems of the projects that own the task and its dependencies."""
    projects = {p for t in [task, *task["dependencies"]] for p in t["projects"]}
    return "-".join(sorted({p.split(":", 1)[0] for p in projects}))


def task_cache_mode(ecosystems: str, save_cache: str | None, task_cache: str | None) -> str:
    """Read-only unless saving; then write-only for Rust, so it compiles and
    rust-cache saves a warm target/. From `SAVE_CACHE` and `TASK_CACHE`."""
    if task_cache == "off":
        return "off"
    if save_cache != "true":
        return "read-only"
    return "write-only" if "cargo" in ecosystems.split("-") else "read-write"


def plan(tasks: Iterable[Mapping]) -> dict:
    """One matrix entry per selected task, from `--affected-json`'s `tasks`.

    A task another selected task runs gets no job, so an app group gets one.
    """
    tasks = list(tasks)
    run_by_others = {dep["name"] for task in tasks for dep in task["dependencies"]}
    return {
        "include": [
            {
                "project": task_dir(t["name"]),
                "project-key": cache_segment(task_dir(t["name"])),
                "task": t["name"],
                "ecosystems": ecosystems_of(t),
            }
            for t in sorted(tasks, key=lambda t: t["name"])
            if t["name"] not in run_by_others
        ]
    }


# File extension -> CodeQL language. Any other extension starts no scan.
LANGUAGES = {
    ".go": "go",
    ".py": "python",
    ".pyi": "python",
    ".rs": "rust",
    ".js": "javascript-typescript",
    ".jsx": "javascript-typescript",
    ".mjs": "javascript-typescript",
    ".cjs": "javascript-typescript",
    ".ts": "javascript-typescript",
    ".tsx": "javascript-typescript",
    ".mts": "javascript-typescript",
    ".cts": "javascript-typescript",
}
WORKFLOWS = (".github/workflows/", ".github/actions/")


def codeql_languages(files: Iterable[str]) -> dict:
    """One CodeQL matrix entry per language whose source files changed.

    Go has no `none` build mode, so it builds with the toolset's Go.
    """
    files = list(files)
    languages = {LANGUAGES.get(os.path.splitext(f)[1]) for f in files} - {None}
    if any(f.startswith(WORKFLOWS) for f in files):
        languages.add("actions")
    return {
        "include": [
            {"language": language, "build-mode": "autobuild" if language == "go" else "none"}
            for language in sorted(languages)
        ]
    }


DEPLOYMENTS = "environments/*/*/deployment.toml"


def changes_deployment(files: Iterable[str]) -> bool:
    """Whether a Deployment's `deployment.toml` is among the changed files."""
    return any(PurePosixPath(f).full_match(DEPLOYMENTS) for f in files)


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


def explain(projects: Iterable[Mapping]) -> str:
    """Why each project is affected, from `--affected-json`'s `projects`."""
    return "".join(
        f"{p['id']}: {', '.join(' '.join(map(str, r.values())) for r in p['reasons'])}\n"
        for p in projects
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


def ci_revisions(env: Mapping[str, str]) -> tuple[str, str]:
    """This Actions run's base, and on a push the commit before it.

    No base, outside Actions too or when there is no usable one, means a full
    run.
    """
    event = env.get("GITHUB_EVENT_NAME")
    if env.get("FULL") == "true" or event not in ("pull_request", "push"):
        return "", ""
    if event == "push":
        with open(env["GITHUB_EVENT_PATH"]) as f:
            return "", json.load(f)["before"]
    ref = f"origin/{env['GITHUB_BASE_REF']}"
    result = subprocess.run(("git", "merge-base", ref, "HEAD"), capture_output=True, text=True)
    if result.returncode != 0:
        sys.stderr.write(f"{result.stderr}no merge base with {ref}: a full run.\n")
        return "", ""
    return result.stdout.strip(), ""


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


def lint_tools(path: str = LINT_TOOLS) -> str:
    """The lint-only tools, comma-separated, for `MISE_DISABLE_TOOLS`."""
    with open(path, "rb") as f:
        return ",".join(tomllib.load(f)["tools"])


def main(argv: list[str]) -> int:
    base, before = ci_revisions(os.environ)
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--base",
        default=base,
        help="the merge base; defaults to the Actions event's base, and is none (a full run)"
        " outside Actions or when FULL=true",
    )
    parser.add_argument("--head", default="HEAD")
    parser.add_argument(
        "--changes-base",
        default=before,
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
    if full:
        sys.stderr.write("Full run\n")
    else:
        sys.stderr.write(f"Comparing {args.base}...{args.head}\n{explain(selected['projects'])}")
    save_cache, task_cache = os.environ.get("SAVE_CACHE"), os.environ.get("TASK_CACHE")
    matrix = {
        "include": [
            job | {"task-cache": task_cache_mode(job["ecosystems"], save_cache, task_cache)}
            for job in plan(selected["tasks"])["include"]
        ]
    }
    files = changed_files(*revisions)
    changes = codeql_revisions(revisions, args.head, args.changes_base if full else "")
    codeql = codeql_languages(files if changes == revisions else changed_files(*changes))
    preview = os.environ.get("GITHUB_EVENT_NAME") == "pull_request" and changes_deployment(files)

    print(json.dumps({"matrix": matrix, "codeql": codeql}, indent=2))
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as f:
            f.write(f"base={args.base}\n")
            f.write(f"matrix={json.dumps(matrix)}\n")
            f.write(f"any={'true' if matrix['include'] else 'false'}\n")
            f.write(f"codeql={json.dumps(codeql)}\n")
            f.write(f"codeql_any={'true' if codeql['include'] else 'false'}\n")
            f.write(f"disable_tools={lint_tools()}\n")
            f.write(f"preview={'true' if preview else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
