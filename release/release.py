"""Release the monorepo's apps with git-cliff, one release pull request each.
The commands and their arguments are the `//release:*` tasks in mise.

Every top-level directory in apps/ is an app (docs/adr/0023). Its release
covers commits under its root and under every project it depends on in
mise's project graph, so a library change releases the apps that use it.
Tags are `<name>-v<version>`. `prepare` records the version in the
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
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
CLIFF_CONFIG = HERE / "cliff.toml"
APPS = "apps"
VERSION_FILE = ".release-version"
# Manifests with a version field, in the order they're looked for, and the
# lockfile at the repository root that records each package's version too.
MANIFESTS = ("pyproject.toml", "Cargo.toml", "package.json")
LOCKFILES = {"pyproject.toml": "uv.lock", "Cargo.toml": "Cargo.lock"}


def run(*args: str, env: Mapping[str, str] | None = None, input: str | None = None) -> str:
    full_env = {**os.environ, **(env or {})}
    result = subprocess.run(
        args, check=True, capture_output=True, text=True, input=input, env=full_env
    )
    return result.stdout


def gh(*args: str, input: str = "") -> str:
    # Without colour, even under CI's CLICOLOR_FORCE: escape codes broke parsing (#85).
    try:
        return run("gh", *args, env={"NO_COLOR": "1", "CLICOLOR_FORCE": "0"}, input=input)
    except subprocess.CalledProcessError as error:
        error.add_note(error.stderr.strip())
        raise


def emit(key: str, value: Any) -> None:
    """Print `value` as JSON, and write it to $GITHUB_OUTPUT as `key` when set."""
    text = json.dumps(value)
    print(text)
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as f:
            f.write(f"{key}={text}\n")


def repository() -> str:
    """`owner/name` on GitHub: GITHUB_REPOSITORY, or the `origin` remote's."""
    return os.environ.get("GITHUB_REPOSITORY") or re.sub(
        r"^.*github\.com[:/]|\.git$", "", run("git", "remote", "get-url", "origin").strip()
    )


def find_apps() -> dict[str, str]:
    """App name to project root: each top-level directory in apps/ with tracked files."""
    files = run("git", "ls-files", "--", APPS).splitlines()
    names = sorted({f.split("/")[1] for f in files if f.count("/") > 1})
    return {name: f"{APPS}/{name}" for name in names}


@dataclass(frozen=True)
class App:
    """An app, and what its tasks say it can do (docs/adr/0024, 0025)."""

    name: str
    root: str
    # mise's task names, such as //apps/shop:deploy; other projects' are ignored.
    tasks: frozenset[str]

    def has(self, task: str) -> bool:
        return f"//{self.root}:{task}" in self.tasks

    @property
    def kind(self) -> str | None:
        """How it deploys: "pages", "pulumi", or None when it isn't deployable."""
        if self.has("pages"):
            return "pages"
        return "pulumi" if self.has("preview") and self.has("deploy") else None

    @property
    def deployable(self) -> bool:
        return self.kind is not None

    @property
    def previews(self) -> bool:
        return self.has("preview")

    def with_tasks(self, tasks: Iterable[str]) -> App:
        """The app with these tasks instead, such as its release's."""
        return replace(self, tasks=frozenset(tasks))


def apps() -> dict[str, App]:
    """App name to App, with the tasks mise lists."""
    tasks = frozenset(task_names())
    return {name: App(name, root, tasks) for name, root in find_apps().items()}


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


def tag(name: str, version: str) -> str:
    return f"{name}-v{version}"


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
    pattern = f"^{re.escape(name)}-v[0-9]"
    options = ("--config", str(CLIFF_CONFIG), "--tag-pattern", pattern, *include_args(roots))
    return run("git-cliff", *options, *args, env=env)


def has_unreleased_commits(name: str, roots: list[str]) -> bool:
    context = json.loads(cliff(name, roots, "--unreleased", "--context"))
    return any(release["commits"] for release in context)


def next_version(name: str, roots: list[str]) -> str:
    bumped = cliff(name, roots, "--bumped-version").strip().splitlines()[-1]
    return bumped.removeprefix(f"{name}-v")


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
    url = f"https://github.com/{repository()}/releases/tag/{tag(name, version)}"
    args = ("--unreleased", "--tag", tag(name, version), write, str(changelog))
    cliff(name, roots, *args, heading=f"{name} [v{version}]({url})")
    # git-cliff ends the file with a blank line, which hk's end-of-file check fails.
    changelog.write_text(changelog.read_text().rstrip("\n") + "\n")
    write_version(root, version)
    return release_notes(root, name, version)


def release_commit(name: str, version: str) -> str:
    """The commit that released `version`, from its release pull request's title."""
    title = rf"chore\(release\): {re.escape(name)} v{re.escape(version)}"
    return run("git", "log", "-1", "--format=%H", "-E", f"--grep=^{title}( |$)").strip()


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


def tag_commit(name: str) -> str | None:
    """The commit the tag `name` points at, if the tag exists."""
    try:
        return run("git", "rev-parse", "-q", "--verify", f"refs/tags/{name}^{{commit}}").strip()
    except subprocess.CalledProcessError:
        return None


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


def changelog_sections(changelog: str) -> list[tuple[str, str]]:
    """Each `## ` section of a changelog, newest first: its heading and body."""
    sections = re.split(r"^## ", changelog, flags=re.MULTILINE)[1:]
    return [(heading, body) for heading, _, body in (s.partition("\n") for s in sections)]


def heads_release(heading: str, name: str, version: str) -> bool:
    """Whether a changelog section with this heading is `version`'s."""
    return heading.startswith(f"{name} [v{version}]")


def release_notes(root: str, name: str, version: str) -> str:
    """The body of `version`'s section in the package's changelog."""
    changelog = (Path(root) / "CHANGELOG.md").read_text()
    for heading, body in changelog_sections(changelog):
        if heads_release(heading, name, version):
            return body.strip() + "\n"
    sys.exit(f"{name} {version} has no section in {name}'s changelog")


def task_names() -> set[str]:
    return {task["name"] for task in json.loads(run("mise", "tasks", "ls", "--all", "--json"))}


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


def plan_command(packages: Mapping[str, str]) -> None:
    pending = plan(package_roots(project_graph(), packages))
    emit("releases", [{"package": n, "version": v} for n, v in pending.items()])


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
