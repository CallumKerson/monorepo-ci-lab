"""Release the monorepo's apps with git-cliff, through a release pull request.

    release.py plan      print the packages the next release would bump, as JSON
    release.py prepare   write their changelogs and the manifest, print the notes
    release.py tag       tag every manifest version that has no tag yet

packages.toml names the projects released on their own. A package's release
covers commits under its root and under the roots of every project it depends
on in mise's project graph (`mise tasks graph --json`), so a library change
releases the apps that use it. Tags are `<name>-<version>`.

manifest.json records each package's latest version. `prepare` writes it in
the release pull request and `tag` reads it after the merge, so the tags are
the versions the pull request showed, not versions worked out again.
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
MANIFEST = HERE / "manifest.json"
CLIFF_CONFIG = HERE / "cliff.toml"


def run(*args: str, env: Mapping[str, str] | None = None) -> str:
    return subprocess.run(
        args, check=True, capture_output=True, text=True, env={**os.environ, **(env or {})}
    ).stdout


def load_packages() -> dict[str, str]:
    """Package name to project root."""
    return tomllib.loads(PACKAGES.read_text())["packages"]


def load_manifest() -> dict[str, str]:
    return json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}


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


def prepare(roots: Mapping[str, list[str]], packages: Mapping[str, str]) -> str:
    releases = plan(roots)
    manifest = load_manifest()
    notes = []
    for name, version in releases.items():
        tag = f"{name}-{version}"
        changelog = Path(packages[name]) / "CHANGELOG.md"
        write = "--prepend" if changelog.exists() else "--output"
        cliff(name, roots[name], "--unreleased", "--tag", tag, write, str(changelog))
        notes.append(cliff(name, roots[name], "--unreleased", "--tag", tag, "--strip", "all"))
        manifest[name] = version
    if releases:
        MANIFEST.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return "\n".join(notes)


def missing_tags(manifest: Mapping[str, str], existing: Iterable[str]) -> list[str]:
    tags = {f"{name}-{version}" for name, version in manifest.items()}
    return sorted(tags - set(existing))


def tag() -> list[str]:
    created = missing_tags(load_manifest(), run("git", "tag", "--list").split())
    for tag_name in created:
        run("git", "tag", tag_name)
    return created


def main() -> None:
    os.chdir(run("git", "rev-parse", "--show-toplevel").strip())
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "tag":
        print("\n".join(tag()))
        return
    if command not in ("plan", "prepare"):
        sys.exit(__doc__)
    packages = load_packages()
    roots = package_roots(project_graph(), packages)
    if command == "plan":
        print(json.dumps(plan(roots), indent=2))
    elif notes := prepare(roots, packages):
        print(notes)


if __name__ == "__main__":
    main()
