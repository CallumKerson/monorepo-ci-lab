"""Release the monorepo's apps with git-cliff, one release pull request each.

    release.py plan          print the packages with changes to release, as JSON
    release.py prepare NAME  write NAME's changelog and version, print the notes
    release.py tag           tag every recorded version that has no tag yet
    release.py check BASE    fail if a release since BASE missed changes

packages.toml names the projects released on their own. A package's release
covers commits under its root and under the roots of every project it depends
on in mise's project graph (`mise tasks graph --json`), so a library change
releases the apps that use it. Tags are `<name>-<version>`.

Each package's latest version is in `.release-version` in its root. `prepare`
writes it in the package's release pull request and `tag` reads it after the
merge, so the tag is the version the pull request showed, not one worked out
again. One file per package keeps the release pull requests from conflicting,
so each package is released whenever its pull request is merged.

A release pull request in the merge queue can go stale: a change that merges
ahead of it would ship in its release without being in its changelog. `check`
runs in the merge queue and fails the group in that case, so the queue drops
the pull request and the release workflow refreshes it.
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
    # git-cliff ends the file with a blank line, which hk's end-of-file check fails.
    changelog.write_text(changelog.read_text().rstrip("\n") + "\n")
    (Path(root) / VERSION_FILE).write_text(f"{version}\n")
    return cliff(name, roots, "--unreleased", "--tag", tag, "--strip", "all")


def missing_tags(versions: Mapping[str, str], existing: Iterable[str]) -> list[str]:
    tags = {f"{name}-{version}" for name, version in versions.items()}
    return sorted(tags - set(existing))


def release_commit(root: str) -> str:
    """The last commit that changed the package's recorded version: its release."""
    return run("git", "log", "-1", "--format=%H", "--", str(Path(root) / VERSION_FILE)).strip()


def tag(packages: Mapping[str, str]) -> list[str]:
    """Tag each recorded version that has no tag, at the commit that recorded it.

    Not at HEAD: a merge queue can land a release with later commits in one
    push, and a run can start a few pushes late, so HEAD may hold changes
    the release pull request didn't include.
    """
    versions = released_versions(packages)
    names = {f"{name}-{version}": name for name, version in versions.items()}
    created = missing_tags(versions, run("git", "tag", "--list").split())
    for tag_name in created:
        run("git", "tag", tag_name, release_commit(packages[names[tag_name]]))
    return created


def changelog_commits(changelog: Path) -> set[str]:
    """Short commit IDs listed in the changelog's latest section."""
    sections = re.split(r"^## ", changelog.read_text(), flags=re.MULTILINE)
    latest = sections[1] if len(sections) > 1 else ""
    return set(re.findall(r"\(([0-9a-f]{7})\)$", latest, flags=re.MULTILINE))


def unreleased_commits(name: str, roots: list[str]) -> set[str]:
    context = json.loads(cliff(name, roots, "--unreleased", "--context"))
    return {commit["id"][:7] for release in context for commit in release["commits"]}


def stale_releases(
    base: str, roots: Mapping[str, list[str]], packages: Mapping[str, str]
) -> list[str]:
    """Releases recorded since `base` whose changelog misses releasable commits.

    Each is checked at its own release commit, so a change merged after the
    release (later in the same merge group) doesn't count against it.
    """
    changed = set(run("git", "diff", "--name-only", base, "HEAD").split())
    released = [name for name, root in packages.items() if f"{root}/{VERSION_FILE}" in changed]
    if not released:
        return []
    # Back to the branch afterwards, or to the commit when HEAD is detached
    # (as in the merge queue's checkout).
    branch = run("git", "branch", "--show-current").strip()
    start = branch or run("git", "rev-parse", "HEAD").strip()
    stale = []
    try:
        for name in released:
            root = packages[name]
            run("git", "checkout", "-q", "--detach", release_commit(root))
            missing = unreleased_commits(name, roots[name]) - changelog_commits(
                Path(root) / "CHANGELOG.md"
            )
            if missing:
                stale.append(f"{name}: its changelog misses {', '.join(sorted(missing))}")
    finally:
        run("git", "checkout", "-q", start)
    return stale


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
    elif command == "check" and len(args) == 1:
        stale = stale_releases(args[0], package_roots(project_graph(), packages), packages)
        for line in stale:
            print(f"Stale release pull request: {line}; the release workflow refreshes it.")
        sys.exit(1 if stale else 0)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
