"""Release the monorepo's apps with git-cliff, one release pull request each.

    release.py plan          print the packages with changes to release, as JSON
    release.py prepare NAME  write NAME's changelog and version, print the notes
    release.py tag           tag every recorded version that has no tag yet

packages.toml names the projects released on their own. A package's release
covers commits under its root and under the roots of every project it depends
on in mise's project graph (`mise tasks graph --json`), so a library change
releases the apps that use it. Tags are `<name>-<version>`.

Each package's latest version is in `.release-version` in its root. `prepare`
writes it in the package's release pull request and `tag` reads it after the
merge, so the tag is the version the pull request showed, not one worked out
again. One file per package keeps the release pull requests from conflicting,
so each package is released whenever its pull request is merged.
"""

import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGES = HERE / "packages.toml"
CLIFF_CONFIG = HERE / "cliff.toml"
VERSION_FILE = ".release-version"


def run(*args: str, env: Mapping[str, str] | None = None) -> str:
    return subprocess.run(
        args, check=True, capture_output=True, text=True, env={**os.environ, **(env or {})}
    ).stdout


def load_packages() -> dict[str, str]:
    """Package name to project root."""
    return tomllib.loads(PACKAGES.read_text())["packages"]


def released_versions(packages: Mapping[str, str]) -> dict[str, str]:
    """Each package's latest released version, for those released before."""
    files = {name: Path(root) / VERSION_FILE for name, root in packages.items()}
    return {name: file.read_text().strip() for name, file in files.items() if file.exists()}


def project_graph() -> Mapping:
    return json.loads(run("mise", "tasks", "graph", "--json"))


def dependency_roots(graph: Mapping, root: str) -> list[str]:
    """Roots of every project the project at `root` depends on, transitively."""
    projects = {p["id"]: p for p in graph["projects"]}
    by_root = {p["root"]: p["id"] for p in graph["projects"]}
    seen: set[str] = set()
    pending = list(projects[by_root[root]]["dependencies"])
    while pending:
        project_id = pending.pop()
        if project_id not in seen:
            seen.add(project_id)
            pending.extend(projects[project_id]["dependencies"])
    return sorted(projects[p]["root"] for p in seen)


def include_args(roots: Iterable[str]) -> list[str]:
    # A root is a directory or, for toolsets and the README, a single file.
    paths = [path for root in roots for path in (root, f"{root}/**")]
    return [arg for path in paths for arg in ("--include-path", path)]


def cliff(name: str, roots: list[str], *args: str) -> str:
    return run(
        "git-cliff",
        "--config",
        str(CLIFF_CONFIG),
        "--tag-pattern",
        f"^{re.escape(name)}-[0-9]",
        *include_args(roots),
        *args,
        # A package's first version must match its tag pattern too.
        env={"GIT_CLIFF__BUMP__INITIAL_TAG": f"{name}-0.1.0"},
    )


def has_unreleased_commits(name: str, roots: list[str]) -> bool:
    context = json.loads(cliff(name, roots, "--unreleased", "--context"))
    return any(release["commits"] for release in context)


def next_version(name: str, roots: list[str]) -> str:
    bumped = cliff(name, roots, "--bumped-version").strip().splitlines()[-1]
    return bumped.removeprefix(f"{name}-")


def package_roots(graph: Mapping, packages: Mapping[str, str]) -> dict[str, list[str]]:
    return {name: [root, *dependency_roots(graph, root)] for name, root in packages.items()}


def plan(roots: Mapping[str, list[str]]) -> dict[str, str]:
    return {
        name: next_version(name, paths)
        for name, paths in roots.items()
        if has_unreleased_commits(name, paths)
    }


def prepare(name: str, roots: list[str], root: str) -> str:
    """Write one package's next changelog section and version; return the notes."""
    if not has_unreleased_commits(name, roots):
        return ""
    version = next_version(name, roots)
    tag = f"{name}-{version}"
    changelog = Path(root) / "CHANGELOG.md"
    write = "--prepend" if changelog.exists() else "--output"
    cliff(name, roots, "--unreleased", "--tag", tag, write, str(changelog))
    (Path(root) / VERSION_FILE).write_text(f"{version}\n")
    return cliff(name, roots, "--unreleased", "--tag", tag, "--strip", "all")


def missing_tags(versions: Mapping[str, str], existing: Iterable[str]) -> list[str]:
    tags = {f"{name}-{version}" for name, version in versions.items()}
    return sorted(tags - set(existing))


def tag(packages: Mapping[str, str]) -> list[str]:
    created = missing_tags(released_versions(packages), run("git", "tag", "--list").split())
    for tag_name in created:
        run("git", "tag", tag_name)
    return created


def main() -> None:
    os.chdir(run("git", "rev-parse", "--show-toplevel").strip())
    command, *args = sys.argv[1:] or [""]
    packages = load_packages()
    if command == "tag" and not args:
        print("\n".join(tag(packages)))
    elif command == "plan" and not args:
        releases = plan(package_roots(project_graph(), packages))
        print(json.dumps([{"package": n, "version": v} for n, v in releases.items()]))
    elif command == "prepare" and len(args) == 1 and args[0] in packages:
        name = args[0]
        roots = package_roots(project_graph(), {name: packages[name]})[name]
        if notes := prepare(name, roots, packages[name]):
            print(notes)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
