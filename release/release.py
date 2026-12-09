"""Release the monorepo's apps with git-cliff, one release pull request each.

    release.py plan [--skip-queued]  print the packages with changes to release,
                                     as JSON (skipping any whose release pull
                                     request is in the merge queue)
    release.py prepare NAME          write NAME's changelog and version, print
                                     the notes
    release.py publish               create a GitHub release for each merged
                                     release that has none; print the new ones
                                     to build or deploy, as JSON: "assets"
                                     (build and binary), "binary" and
                                     "deployable"
    release.py check BASE            fail if a release since BASE missed changes

Every top-level directory in apps/ with files in git is an app, named after
its directory, and is released on its own (docs/adr/0023). An app group such
as apps/shop is one app; its components aren't apps of their own. Nothing
outside apps/ is released. An app's release covers commits under its root and
under the roots of every project it depends on in mise's project graph
(`mise tasks graph --json`), so a library change releases the apps that use
it. Tags are `<name>-v<version>`, and each release is titled `<name>
v<version>`; its notes are its changelog section's body, as is its release
pull request's description. Each changelog section is headed
`## <name> [v<version>](<release URL>) (<date>)`. Tags and pull request titles
from before the `v` (`<name>-<version>`) still count as releases.

Each package records its version in its manifest's own version field
(pyproject.toml, Cargo.toml or package.json), also updating the version that
uv.lock or Cargo.lock records for it. A package with no manifest at its root
(Go modules, app groups) uses a `.release-version` file there instead, and
`prepare` also writes that version into every manifest below it, so an app
group's components carry their app's version. `prepare`
writes the version in the package's release pull request, titled
`chore(release): <name> v<version>`. After the merge, `publish` creates a
GitHub release for the commit that pull request merged as, and GitHub creates
its tag, so the release is the version the pull request showed, not one
worked out again. A manifest's version from before any release has no such
commit, so it isn't released. Each package's files are its own, so the
release pull requests don't conflict and each package is released whenever
its pull request is merged (the lockfile lines differ too).

A release pull request in the merge queue can go stale: a change that merges
ahead of it would ship in its release without being in its changelog. `check`
runs in the merge queue and fails the group in that case, so the queue drops
the pull request and the release workflow refreshes it.

`publish` and `plan --skip-queued` call GitHub's API with the token in
GH_TOKEN, for the repository in GITHUB_REPOSITORY (`owner/name`, as Actions
sets it). `prepare` links the release from the changelog with it too, or with
the `origin` remote's repository when it isn't set.

`publish` and `plan` also write their JSON to $GITHUB_OUTPUT when it is set,
as `published` and `releases`, so each workflow step is one call that fails
when the script does. `published` lists the new releases to build (`assets`,
`binary`) and offer to the deploy tooling (`deployable`).
"""

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Iterable, Mapping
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


def run(*args: str, env: Mapping[str, str] | None = None) -> str:
    return subprocess.run(
        args, check=True, capture_output=True, text=True, env={**os.environ, **(env or {})}
    ).stdout


def emit(key: str, value: Any) -> None:
    """Print `value` as JSON, and write it to $GITHUB_OUTPUT as `key` when set."""
    text = json.dumps(value)
    print(text)
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as f:
            f.write(f"{key}={text}\n")


def github(path: str, body: Mapping[str, Any] | None = None, method: str | None = None) -> Any:
    """Call GitHub's API: GET, or POST with `body`, unless `method` says
    otherwise. None when it answers with no content, or a GET answers 404;
    a write that answers 404 raises, as it changed nothing."""
    request = urllib.request.Request(
        os.environ.get("GITHUB_API_URL", "https://api.github.com") + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {os.environ['GH_TOKEN']}",
            "Accept": "application/vnd.github+json",
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(request) as response:
            text = response.read()
            return json.loads(text) if text else None
    except urllib.error.HTTPError as error:
        if error.code == 404 and request.get_method() == "GET":
            return None
        raise


def find_apps() -> dict[str, str]:
    """App name to project root: each top-level directory in apps/ that git tracks.

    Tracked files only, so a directory left behind with just ignored files
    (node_modules, say) isn't an app.
    """
    files = run("git", "ls-files", "--", APPS).splitlines()
    names = sorted({f.split("/")[1] for f in files if f.count("/") > 1})
    return {name: f"{APPS}/{name}" for name in names}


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


def recorded_version(root: str, rev: str | None = None) -> str | None:
    """The package's version at `rev` (the working tree by default), if any."""
    path = version_path(root)
    try:
        text = run("git", "show", f"{rev}:{path}") if rev else path.read_text()
    except subprocess.CalledProcessError, FileNotFoundError:
        return None
    if path.name == VERSION_FILE:
        return text.strip() or None
    return version_match(path, text).group(1)


def write_version(root: str, version: str) -> None:
    """Record the package's version.

    An app with no manifest at its root (an app group) records it in
    .release-version, and every manifest in its components follows it.
    """
    path = version_path(root)
    if path.name == VERSION_FILE:
        path.write_text(f"{version}\n")
        for manifest in component_manifests(root):
            write_manifest_version(manifest, version)
    else:
        write_manifest_version(path, version)


def component_manifests(root: str) -> list[Path]:
    """The manifests git tracks below `root`, at any depth."""
    files = run("git", "ls-files", "--", root).splitlines()
    return [Path(f) for f in files if Path(f).name in MANIFESTS]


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


def released_versions(packages: Mapping[str, str], rev: str | None = None) -> dict[str, str]:
    """Each package's recorded version, for those that record one."""
    versions = {name: recorded_version(root, rev) for name, root in packages.items()}
    return {name: version for name, version in versions.items() if version}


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


def legacy_tag(name: str, version: str) -> str:
    """The tag releases had before tags took a `v`."""
    return f"{name}-{version}"


def include_args(roots: Iterable[str]) -> list[str]:
    # A root is a directory or, for toolsets and the README, a single file.
    paths = [path for root in roots for path in (root, f"{root}/**")]
    return [arg for path in paths for arg in ("--include-path", path)]


def cliff(name: str, roots: list[str], *args: str, heading: str = "") -> str:
    """Run git-cliff on the package; `heading` heads the section it writes."""
    return run(
        "git-cliff",
        "--config",
        str(CLIFF_CONFIG),
        "--tag-pattern",
        f"^{re.escape(name)}-v?[0-9]",
        *include_args(roots),
        *args,
        env={
            # A package's first version must match its tag pattern too.
            "GIT_CLIFF__BUMP__INITIAL_TAG": tag(name, "0.1.0"),
            "RELEASE_HEADING": heading,
            # Its own scope is left out of its changelog (see cliff.toml).
            "RELEASE_PACKAGE": name,
        },
    )


def repository() -> str:
    """`owner/name` on GitHub: GITHUB_REPOSITORY, or the `origin` remote's."""
    if repo := os.environ.get("GITHUB_REPOSITORY"):
        return repo
    url = run("git", "remote", "get-url", "origin").strip()
    return re.sub(r"^.*github\.com[:/]|\.git$", "", url)


def release_heading(name: str, version: str) -> str:
    url = f"https://github.com/{repository()}/releases/tag/{tag(name, version)}"
    return f"{name} [v{version}]({url})"


def has_unreleased_commits(name: str, roots: list[str]) -> bool:
    context = json.loads(cliff(name, roots, "--unreleased", "--context"))
    return any(release["commits"] for release in context)


def next_version(name: str, roots: list[str]) -> str:
    bumped = cliff(name, roots, "--bumped-version").strip().splitlines()[-1]
    return bumped.removeprefix(f"{name}-").removeprefix("v")


def package_roots(graph: Mapping, packages: Mapping[str, str]) -> dict[str, list[str]]:
    return {name: [root, *dependency_roots(graph, root)] for name, root in packages.items()}


def plan(roots: Mapping[str, list[str]]) -> dict[str, str]:
    return {
        name: next_version(name, paths)
        for name, paths in roots.items()
        if has_unreleased_commits(name, paths)
    }


def prepare(name: str, roots: list[str], root: str) -> str:
    """Write one package's next changelog section and version; return the notes.

    The notes are the section's body: the release pull request's title names
    the package and version already.
    """
    if awaiting_publish(name, root) or not has_unreleased_commits(name, roots):
        return ""
    version = next_version(name, roots)
    changelog = Path(root) / "CHANGELOG.md"
    write = "--prepend" if changelog.exists() else "--output"
    cliff(
        name,
        roots,
        "--unreleased",
        "--tag",
        tag(name, version),
        write,
        str(changelog),
        heading=release_heading(name, version),
    )
    # git-cliff ends the file with a blank line, which hk's end-of-file check fails.
    changelog.write_text(changelog.read_text().rstrip("\n") + "\n")
    write_version(root, version)
    return release_notes(root, name, version)


def release_commit(name: str, version: str) -> str:
    """The commit that released `version`, from its release pull request's title.

    Titles took a `v` (`<name> v<version>`) after the first releases.
    """
    escaped = (re.escape(part) for part in (name, version))
    title = r"chore\(release\): {} v?{}".format(*escaped)
    return run("git", "log", "-1", "--format=%H", "-E", f"--grep=^{title}( |$)").strip()


def awaiting_publish(name: str, root: str) -> bool:
    """Whether a merged release pull request recorded the version, untagged yet.

    The release workflow can merge a release pull request between planning and
    preparing. Until `publish` tags it, git-cliff counts its commits as
    unreleased, and preparing again would open a second pull request for the
    same version. The next run publishes it, then prepares what came after.
    """
    version = recorded_version(root)
    if not version or not release_commit(name, version):
        return False
    tags = run("git", "tag", "--list", tag(name, version), legacy_tag(name, version))
    return not tags.strip()


def releases(packages: Mapping[str, str]) -> list[dict[str, str]]:
    """Each package's recorded version that a release pull request merged.

    Its target is the commit that pull request merged as, not HEAD: a merge
    queue can land a release with later commits in one push, and a run can
    start a few pushes late, so HEAD may hold changes the release didn't
    include.
    """
    found = []
    for name, version in released_versions(packages).items():
        if target := release_commit(name, version):
            found.append(
                {
                    "package": name,
                    "version": version,
                    "tag": tag(name, version),
                    "legacy_tag": legacy_tag(name, version),
                    "target": target,
                    "title": f"{name} v{version}",
                    "notes": release_notes(packages[name], name, version),
                }
            )
    return found


def tag_commit(name: str) -> str | None:
    """The commit the tag `name` points at, if the tag exists."""
    ref = f"refs/tags/{name}^{{commit}}"
    try:
        return run("git", "rev-parse", "--verify", "--quiet", ref).strip()
    except subprocess.CalledProcessError:
        return None


def publish(packages: Mapping[str, str]) -> list[dict[str, str]]:
    """Create a GitHub release, and so its tag, for each release that has none.

    Every merged release, not only the latest, so one a failed run missed is
    made by the next. Fetches the tags after, so git-cliff sees them. Returns
    the releases created, each as its package, version, tag and commit.

    Stops before creating any if a missing release's tag already exists at
    another commit: GitHub would release the tag's commit, ignoring the
    target, and the jobs that build at the tag would fail far from the cause.
    """
    repo = os.environ["GITHUB_REPOSITORY"]
    missing = [
        release
        for release in releases(packages)
        if all(
            github(f"/repos/{repo}/releases/tags/{t}") is None
            for t in (release["tag"], release["legacy_tag"])
        )
    ]
    clashes = [r["tag"] for r in missing if tag_commit(r["tag"]) not in (None, r["target"])]
    if clashes:
        sys.exit(f"Tags already at another commit than their release: {', '.join(clashes)}")
    for release in missing:
        body = {
            "tag_name": release["tag"],
            "target_commitish": release["target"],
            "name": release["title"],
            "body": release["notes"],
        }
        github(f"/repos/{repo}/releases", body)
    if missing:
        run("git", "fetch", "--quiet", "--tags")
    return [
        {
            "package": release["package"],
            "version": release["version"],
            "tag": release["tag"],
            "commit": release["target"],
        }
        for release in missing
    ]


def task_names() -> set[str]:
    return {task["name"] for task in json.loads(run("mise", "tasks", "ls", "--all", "--json"))}


def with_task(
    packages: Mapping[str, str], created: Iterable[Mapping[str, str]], tasks: set[str], task: str
) -> list[dict[str, str]]:
    """The created releases whose package has `task`, each with its root.

    The release workflow runs the task at each one's tag: `build` leaves
    artefacts in the package's dist/ to attach to the release, `binary`
    leaves an executable there on each platform the workflow builds for, to
    attach and sign with packslip.
    """
    return [
        {**r, "root": packages[r["package"]], "task": task}
        for r in created
        if f"//{packages[r['package']]}:{task}" in tasks
    ]


def deployable(
    packages: Mapping[str, str], created: Iterable[Mapping[str, str]], tasks: set[str]
) -> list[dict[str, str]]:
    """The created releases whose package the deploy tooling can deploy: it
    has a `deploy` task, or a `pages` task (deploy/deploy.py). The release
    workflow offers each to the package's first environment."""
    return [
        {**r, "root": packages[r["package"]]}
        for r in created
        if {f"//{packages[r['package']]}:{task}" for task in ("deploy", "pages")} & tasks
    ]


def queued_branches() -> set[str]:
    """Branches of open pull requests that are in the merge queue."""
    owner, name = os.environ["GITHUB_REPOSITORY"].split("/")
    query = """query($owner: String!, $name: String!) {
      repository(owner: $owner, name: $name) {
        pullRequests(states: OPEN, first: 100) { nodes { headRefName isInMergeQueue } }
      }
    }"""
    data = github("/graphql", {"query": query, "variables": {"owner": owner, "name": name}})
    nodes = data["data"]["repository"]["pullRequests"]["nodes"]
    return {node["headRefName"] for node in nodes if node["isInMergeQueue"]}


def changelog_sections(changelog: str) -> list[tuple[str, str]]:
    """Each `## ` section of a changelog, newest first: its heading and body."""
    sections = re.split(r"^## ", changelog, flags=re.MULTILINE)[1:]
    return [(heading, body) for heading, _, body in (s.partition("\n") for s in sections)]


def heads_release(heading: str, name: str, version: str) -> bool:
    """Whether a changelog section with this heading is `version`'s.

    Sections are headed `<name> [v<version>](...)`, or by the tag before
    headings linked the release.
    """
    tags = (tag(name, version), legacy_tag(name, version))
    return heading.startswith(f"{name} [v{version}]") or heading.split(" ")[0] in tags


def release_notes(root: str, name: str, version: str) -> str:
    """The body of `version`'s section in the package's changelog."""
    changelog = (Path(root) / "CHANGELOG.md").read_text()
    for heading, body in changelog_sections(changelog):
        if heads_release(heading, name, version):
            return body.strip() + "\n"
    sys.exit(f"{name} {version} has no section in {name}'s changelog")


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
    before = released_versions(packages, base)
    after = released_versions(packages)
    released = [name for name in after if before.get(name) != after[name]]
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
            commit = release_commit(name, after[name])
            if not commit:  # a version changed by hand, not a release
                continue
            run("git", "checkout", "-q", "--detach", commit)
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
    packages = find_apps()
    if command == "publish" and not args:
        created = publish(packages)
        tasks = task_names() if created else set()
        build, binary = (with_task(packages, created, tasks, task) for task in ("build", "binary"))
        # Both kinds of build attach what they leave in dist/ to the release.
        emit(
            "published",
            {
                "assets": build + binary,
                "binary": binary,
                "deployable": deployable(packages, created, tasks),
            },
        )
    elif command == "plan" and args in ([], ["--skip-queued"]):
        # A release pull request in the merge queue is left alone: pushing to
        # its branch would take it out of the queue. Changes after it go into
        # the package's next release pull request, once it merges.
        queued = queued_branches() if args else set()
        roots = package_roots(project_graph(), packages)
        pending = {n: roots[n] for n in roots if f"release/{n}" not in queued}
        emit("releases", [{"package": n, "version": v} for n, v in plan(pending).items()])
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
