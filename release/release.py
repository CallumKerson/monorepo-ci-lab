"""Release the monorepo's apps with git-cliff, one release pull request each.
The commands and their arguments are the `//release:*` tasks in mise.

Every top-level directory in apps/ is an app (docs/adr/0023). Its release
covers commits under its root and under every project it depends on in
mise's project graph, so a library change releases the apps that use it.
Tags, release pull request titles and changelog headings follow
libs/release-conventions. `prepare` records the version in the
package's manifest (and lockfile), or `.release-version` where there is
none. `publish` releases the commit the release pull request merged as, so
the version is the one it showed.

GitHub calls go through `gh`, so need GH_TOKEN, and GH_REPO outside a clone
of the repository. `publish` and `plan` also write their JSON to
$GITHUB_OUTPUT, as `published` and `releases`.
"""

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from release_conventions import (
    App,
    apps,
    changelog_heading,
    changelog_sections,
    emit,
    find_apps,
    gh,
    heads_release,
    release_branch,
    release_title,
    run,
    tag,
    tag_commit,
    tag_pattern,
    tag_version,
)

HERE = Path(__file__).resolve().parent
CLIFF_CONFIG = HERE / "cliff.toml"
VERSION_FILE = ".release-version"
# Manifests with a version field, in the order they're looked for, and the
# lockfile at the repository root that records each package's version too.
MANIFESTS = ("pyproject.toml", "Cargo.toml", "package.json")
LOCKFILES = {"pyproject.toml": "uv.lock", "Cargo.toml": "Cargo.lock"}


def version_path(root: str) -> Path:
    """The file that records the package's version."""
    manifests = (Path(root) / name for name in MANIFESTS)
    return next((path for path in manifests if path.exists()), Path(root) / VERSION_FILE)


def field(path: Path, text: str, key: str) -> re.Match[str] | None:
    """`key`'s string value in the manifest's own table ([project] or [package])."""
    if path.name == "package.json":
        return re.search(rf'^  "{key}": "([^"]*)"', text, re.MULTILINE)
    name = "project" if path.name == "pyproject.toml" else "package"
    table = re.search(rf"^\[{name}\]\n(.*?)(?=^\[|\Z)", text, re.MULTILINE | re.DOTALL)
    pattern = re.compile(rf'^{key} = "([^"]*)"', re.MULTILINE)
    return table and pattern.search(text, table.start(1), table.end(1))


def version_match(path: Path, text: str) -> re.Match[str]:
    """The version value in a manifest: its own, not a workspace's."""
    match = field(path, text, "version")
    if not match:
        sys.exit(f"{path} needs its own version field (not version.workspace) to be released")
    return match


def recorded_version(root: str) -> str | None:
    """The package's version in the working tree, if any."""
    path = version_path(root)
    if not path.exists():
        return None
    text = path.read_text()
    if path.name == VERSION_FILE:
        return text.strip() or None
    return version_match(path, text).group(1)


def write_version(root: str, version: str) -> None:
    """Record the package's version: an app group's in .release-version, and
    in every manifest git tracks below it."""
    path = version_path(root)
    if path.name == VERSION_FILE:
        path.write_text(f"{version}\n")
        for file in run("git", "ls-files", "--", root).splitlines():
            if Path(file).name in MANIFESTS:
                write_manifest_version(Path(file), version)
    else:
        write_manifest_version(path, version)


def write_manifest_version(path: Path, version: str) -> None:
    text = path.read_text()
    match = version_match(path, text)
    path.write_text(text[: match.start(1)] + version + text[match.end(1) :])
    # The lockfile's entry for the package, which a version bump would leave stale.
    lockfile = Path(LOCKFILES.get(path.name, ""))
    package = field(path, text, "name")
    if lockfile.name and lockfile.exists() and package:
        entry = rf'(\[\[package\]\]\nname = "{re.escape(package.group(1))}"\nversion = ")[^"]*"'
        lockfile.write_text(re.sub(entry, rf'\g<1>{version}"', lockfile.read_text(), count=1))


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


def cliff(name: str, roots: list[str], *args: str, heading: str = "") -> str:
    """Run git-cliff on the package; `heading` heads the section it writes."""
    env = {
        # A package's first version must match its tag pattern too.
        "GIT_CLIFF__BUMP__INITIAL_TAG": tag(name, "0.1.0"),
        "RELEASE_HEADING": heading,
        # Its own scope is left out of its changelog (see cliff.toml).
        "RELEASE_PACKAGE": name,
    }
    pattern = tag_pattern(name)
    options = ("--config", str(CLIFF_CONFIG), "--tag-pattern", pattern, *include_args(roots))
    return run("git-cliff", *options, *args, env=env)


def has_unreleased_commits(name: str, roots: list[str]) -> bool:
    context = json.loads(cliff(name, roots, "--unreleased", "--context"))
    return any(release["commits"] for release in context)


def next_version(name: str, roots: list[str]) -> str:
    bumped = cliff(name, roots, "--bumped-version").strip().splitlines()[-1]
    version = tag_version(name, bumped)
    if version is None:
        sys.exit(f"git-cliff bumped {name} to {bumped}, which isn't one of its tags")
    return version


def package_roots(graph: Mapping, packages: Mapping[str, str]) -> dict[str, list[str]]:
    return {name: [root, *dependency_roots(graph, root)] for name, root in packages.items()}


def plan(roots: Mapping[str, list[str]]) -> dict[str, str]:
    return {n: next_version(n, p) for n, p in roots.items() if has_unreleased_commits(n, p)}


def prepare(name: str, roots: list[str], root: str) -> str:
    """Write one package's next changelog section and version; return the notes."""
    if awaiting_publish(name, root) or not has_unreleased_commits(name, roots):
        return ""
    version = next_version(name, roots)
    changelog = Path(root) / "CHANGELOG.md"
    write = "--prepend" if changelog.exists() else "--output"
    args = ("--unreleased", "--tag", tag(name, version), write, str(changelog))
    cliff(name, roots, *args, heading=changelog_heading(name, version))
    # git-cliff ends the file with a blank line, which hk's end-of-file check fails.
    changelog.write_text(changelog.read_text().rstrip("\n") + "\n")
    write_version(root, version)
    return release_notes(root, name, version)


def release_commit(name: str, version: str) -> str:
    """The commit that released `version`, from its release pull request's title
    (squash merges add ` (#<number>)`), or an empty string."""
    title = release_title(name, version)
    log = run("git", "log", "--format=%H %s", "--fixed-strings", f"--grep={title}")
    commits = (line.partition(" ") for line in log.splitlines())
    return next((c for c, _, s in commits if s == title or s.startswith(f"{title} ")), "")


def awaiting_publish(name: str, root: str) -> bool:
    """Whether a merged release pull request recorded the version, untagged yet:
    preparing again would open a second pull request for the same version."""
    version = recorded_version(root)
    if not version or not release_commit(name, version):
        return False
    return not run("git", "tag", "--list", tag(name, version)).strip()


def releases(packages: Mapping[str, str]) -> list[dict[str, str]]:
    """Each package's recorded version that a release pull request merged, at
    the merge commit: HEAD may hold later changes."""
    found = []
    for name, root in packages.items():
        version = recorded_version(root)
        if version and (target := release_commit(name, version)):
            notes = release_notes(root, name, version)
            entry = {"package": name, "version": version, "tag": tag(name, version)}
            found.append(entry | {"target": target, "title": f"{name} v{version}", "notes": notes})
    return found


def has_release(tag_name: str) -> bool:
    try:
        gh("release", "view", tag_name, "--json", "tagName")
    except subprocess.CalledProcessError as error:
        if "release not found" in error.stderr:
            return False
        raise
    return True


def publish(packages: Mapping[str, str]) -> list[dict[str, str]]:
    """Create a GitHub release, and so its tag, for every merged release that
    has none, so a run makes what a failed one missed; return those created.
    Stops first if a missing release's tag is at another commit, which GitHub
    would release instead."""
    missing = [release for release in releases(packages) if not has_release(release["tag"])]
    clashes = [r["tag"] for r in missing if tag_commit(r["tag"]) not in (None, r["target"])]
    if clashes:
        sys.exit(f"Tags already at another commit than their release: {', '.join(clashes)}")
    for r in missing:
        args = ("release", "create", r["tag"], "--target", r["target"], "--title", r["title"])
        gh(*args, "--notes-file", "-", input=r["notes"])
    if missing:
        run("git", "fetch", "--quiet", "--tags")
    keys = ("package", "version", "tag")
    return [{k: r[k] for k in keys} | {"commit": r["target"]} for r in missing]


def release_notes(root: str, name: str, version: str) -> str:
    """The body of `version`'s section in the package's changelog."""
    changelog = (Path(root) / "CHANGELOG.md").read_text()
    for heading, body in changelog_sections(changelog):
        if heads_release(heading, name, version):
            return body.strip() + "\n"
    sys.exit(f"{name} {version} has no section in {name}'s changelog")


def published(
    created: list[dict[str, str]], found: Mapping[str, App]
) -> dict[str, list[dict[str, str]]]:
    """`publish`'s output: the created releases to build and attach (`build`
    or `binary` tasks, which leave files in dist/), sign and deploy."""

    def having(can: Callable[[App], bool], **task: str) -> list[dict[str, str]]:
        return [
            r | {"root": found[r["package"]].root} | task
            for r in created
            if can(found[r["package"]])
        ]

    binary = having(lambda app: app.has("binary"), task="binary")
    assets = having(lambda app: app.has("build"), task="build") + binary
    return {"assets": assets, "binary": binary, "deployable": having(lambda app: app.deployable)}


def release_pull_request(name: str, version: str) -> dict[str, str]:
    """What the release workflow needs to open `version`'s release pull request:
    its branch, its title (and its commit's), and the tag the release gets."""
    return {
        "package": name,
        "version": version,
        "tag": tag(name, version),
        "branch": release_branch(name),
        "title": release_title(name, version),
    }


def plan_command(packages: Mapping[str, str]) -> None:
    pending = plan(package_roots(project_graph(), packages))
    emit("releases", [release_pull_request(n, v) for n, v in pending.items()])


def prepare_command(packages: Mapping[str, str], name: str) -> None:
    if name not in packages:
        sys.exit(f"{name} isn't an app")
    roots = package_roots(project_graph(), {name: packages[name]})[name]
    if notes := prepare(name, roots, packages[name]):
        print(notes)


def publish_command(packages: Mapping[str, str]) -> None:
    created = publish(packages)
    emit("published", published(created, apps() if created else {}))


COMMANDS = {"plan": plan_command, "prepare": prepare_command, "publish": publish_command}


def main() -> None:
    command, *args = sys.argv[1:] or [""]
    function = COMMANDS.get(command)
    if function is None or len(args) != function.__code__.co_argcount - 1:
        sys.exit(f"usage: release.py {'|'.join(COMMANDS)} [args]: see the //release:* tasks")
    os.chdir(run("git", "rev-parse", "--show-toplevel").strip())
    function(find_apps(), *args)


if __name__ == "__main__":
    main()
