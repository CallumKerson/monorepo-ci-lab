"""Deploy the monorepo's apps through environments, one Deploy pull request each.

environments.toml lists the environments in order, with their defaults. A
Deployment is environments/<environment>/<app>/: a deployment.toml pinning
the app's released `version` (none means set up, not yet deployed), any
Pulumi stack config, and optionally fnox.toml, its secrets age-encrypted in
profiles `deploy` and `preview`, one per GitHub environment. An app's Chain
is the environments where it has a Deployment.

An app is deployable when it has `preview` and `deploy` tasks, or `pages`.
The tooling knows no app, only these conventions.

A Deploy pull request changes one pin, on branch deploy/<environment>/<app>,
pushed and opened as GH_TOKEN so its workflows run. Pins never move back: a
rollback reverts the Deploy pull request.

Commands that feed a workflow also write their JSON to $GITHUB_OUTPUT:

  deploy.py changed <before> <after>              the Deployments whose pin changed
  deploy.py list [--task <task>]                  every Deployment, or those with a task
  deploy.py open <app> <version>                  the Deploy pull request for a release
  deploy.py promote <app> <environment> <version> the next one, after `version` deployed
  deploy.py checkout <tag> <directory>            a worktree of a release, for `run`
  deploy.py run <app> <environment> <task> [--checkout <directory>] [--secrets <profile>]
                                                  an app's task for an environment
  deploy.py comment <app> <environment> <pr> <log>
                                                  a preview's output on its pull request
  deploy.py issue deploy|smoke|promote|drift <app> <environment> <version>
                                                  an issue about a failed stage or drift

Workflows run this tooling from the pinning checkout and only the app's task
from the release's worktree, so tooling fixes reach every release.
"""

import argparse
import base64
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import release

ENVIRONMENTS = Path("environments")
ORDER_FILE = ENVIRONMENTS / "environments.toml"
SECRETS_FILE = "fnox.toml"
# One per GitHub environment of a Deployment.
PROFILES = ("deploy", "preview")
SECRETS_TABLE = "secrets"
MAIN = "main"
# Release notes in a Deploy pull request; GitHub allows 65,536 characters.
NOTES_LIMIT = 50_000
# Commits pins when git has no identity, as in CI.
BOT = {
    "GIT_AUTHOR_NAME": "github-actions[bot]",
    "GIT_AUTHOR_EMAIL": "41898282+github-actions[bot]@users.noreply.github.com",
    "GIT_COMMITTER_NAME": "github-actions[bot]",
    "GIT_COMMITTER_EMAIL": "41898282+github-actions[bot]@users.noreply.github.com",
}
UPDATE_PULL_REQUEST = """mutation($id: ID!, $title: String!, $body: String!) {
  updatePullRequest(input: {pullRequestId: $id, title: $title, body: $body}) { clientMutationId }
}"""
ENABLE_AUTO_MERGE = """mutation($id: ID!) {
  enablePullRequestAutoMerge(input: {pullRequestId: $id, mergeMethod: SQUASH}) { clientMutationId }
}"""
DISABLE_AUTO_MERGE = """mutation($id: ID!) {
  disablePullRequestAutoMerge(input: {pullRequestId: $id}) { clientMutationId }
}"""
AUTO_MERGE_REQUEST = """query($id: ID!) {
  node(id: $id) { ... on PullRequest { autoMergeRequest { enabledAt } } }
}"""


@dataclass(frozen=True)
class Deployment:
    app: str
    environment: str
    # deployment.toml as written; None when the file is missing.
    settings: Mapping[str, Any] | None

    @property
    def path(self) -> Path:
        return ENVIRONMENTS / self.environment / self.app

    @property
    def version(self) -> str | None:
        return (self.settings or {}).get("version")


def version_key(version: str) -> tuple[Any, ...]:
    """A key that orders versions as semver does: each number by value, a
    pre-release before its release, and build metadata ignored."""
    core, _, pre = version.split("+", 1)[0].partition("-")
    numbers = tuple(int(part) for part in core.split("."))
    if not pre:
        return (numbers, 1, ())
    # Numeric identifiers sort by value, and before alphanumeric ones.
    ids = tuple((0, int(i), "") if i.isdigit() else (1, 0, i) for i in pre.split("."))
    return (numbers, 0, ids)


def read(path: Path, ref: str | None = None) -> str | None:
    """The file's text in the working tree, or at `ref`; None when it isn't there."""
    if ref is None:
        return path.read_text() if path.is_file() else None
    try:
        return release.run("git", "show", f"{ref}:{path}")
    except subprocess.CalledProcessError:
        return None


def environments(ref: str | None = None) -> dict[str, Any]:
    """environments.toml: the `order`, and each environment's defaults."""
    return tomllib.loads(read(ORDER_FILE, ref) or "")


def environment_order(ref: str | None = None) -> list[str]:
    return environments(ref)["order"]


def deployments(ref: str | None = None) -> list[Deployment]:
    """Every directory environments/<environment>/<app>/, from the working tree or `ref`."""
    if ref is None:
        paths = [path for path in ENVIRONMENTS.glob("*/*/") if path.is_dir()]
    else:
        files = release.run("git", "ls-tree", "-r", "--name-only", ref, "--", f"{ENVIRONMENTS}/")
        paths = {Path(*Path(f).parts[:3]) for f in files.splitlines() if len(Path(f).parts) > 3}
    found = []
    for path in sorted(paths):
        text = read(path / "deployment.toml", ref)
        settings = None if text is None else tomllib.loads(text)
        found.append(Deployment(path.name, path.parent.name, settings))
    return found


def auto_merge(deployment: Deployment, config: Mapping[str, Any]) -> bool:
    """Whether the Deployment's pull requests merge themselves."""
    defaults = config.get(deployment.environment, {})
    return bool({**defaults, **(deployment.settings or {})}.get("auto_merge", False))


def kind(root: str, tasks: set[str]) -> str | None:
    """How the app at `root` deploys: "pages", "pulumi", or None when it isn't deployable."""
    if f"//{root}:pages" in tasks:
        return "pages"
    if {f"//{root}:preview", f"//{root}:deploy"} <= tasks:
        return "pulumi"
    return None


# Where mise finds a project's tasks (no app sets task_config.includes).
MISE_CONFIGS = (
    "mise.toml",
    ".mise.toml",
    "mise/config.toml",
    ".mise/config.toml",
    ".config/mise.toml",
    ".config/mise/config.toml",
)
MISE_CONF_D = ".config/mise/conf.d/"
TASK_DIRS = ("mise-tasks/", ".mise-tasks/", "mise/tasks/", ".mise/tasks/", ".config/mise/tasks/")
EXECUTABLE_MODES = ("100755", "120000")


def toml_keys(file: str, ref: str, table: str | None = None) -> set[str]:
    """The keys of the TOML file at `ref`, or of its `table`; none when it
    isn't valid TOML."""
    try:
        found = tomllib.loads(read(Path(file), ref) or "")
    except tomllib.TOMLDecodeError:
        return set()
    return set(found.get(table, {}) if table else found)


def tasks_at(root: str, tag: str) -> set[str] | None:
    """The tasks of the project at `root` at `tag`, read from git; None without the tag.

    Finds file tasks as mise does: executable files and `.toml` files, with or
    without extension, `_default` as its directory, and no dot-names.
    """
    ref = f"refs/tags/{tag}"
    try:
        entries = release.run("git", "ls-tree", "-r", "-z", ref, "--", f"{root}/")
    except subprocess.CalledProcessError:
        return None
    names: set[str] = set()
    for entry in filter(None, entries.split("\0")):
        info, file = entry.split("\t", 1)
        mode = info.split()[0]
        path = file.removeprefix(f"{root}/")
        in_conf_d = path.startswith(MISE_CONF_D) and "/" not in path.removeprefix(MISE_CONF_D)
        if path in MISE_CONFIGS or (in_conf_d and path.endswith(".toml")):
            names |= toml_keys(file, ref, "tasks")
            continue
        task_dir = next((d for d in TASK_DIRS if path.startswith(d)), None)
        if task_dir is None:
            continue
        task = PurePosixPath(path.removeprefix(task_dir))
        if any(part.startswith(".") for part in task.parts):
            continue
        if task.suffix == ".toml":
            names |= toml_keys(file, ref)
        elif mode in EXECUTABLE_MODES:
            if task.name == "_default":
                task = task.parent
            names |= {str(name).replace("/", ":") for name in (task, task.with_suffix(""))}
    return {f"//{root}:{name}" for name in names}


def fetch_tags(tags: Iterable[str]) -> None:
    """Fetch `tags` from origin in one call, keeping a shallow clone shallow."""
    shallow = release.run("git", "rev-parse", "--is-shallow-repository").strip() == "true"
    release.run(
        "git", "fetch", "-q", "--no-tags", *(["--depth", "1"] if shallow else []), "origin",
        *(f"+refs/tags/{tag}:refs/tags/{tag}" for tag in tags), env=origin_env(),
    )  # fmt: skip


def released_tasks(releases: Mapping[str, str]) -> dict[str, set[str] | str]:
    """Each release's tasks, or why they couldn't be read, fetching missing tags first."""
    found = {tag: tasks_at(root, tag) for tag, root in releases.items()}
    reason = "it isn't there after fetching"
    if missing := [tag for tag, tasks in found.items() if tasks is None]:
        try:
            fetch_tags(missing)
            found |= {tag: tasks_at(releases[tag], tag) for tag in missing}
        except subprocess.CalledProcessError as error:
            reason = next(iter(error.stderr.strip().splitlines()), "")
    return {
        tag: f"couldn't fetch {tag} from origin: {reason}" if tasks is None else tasks
        for tag, tasks in found.items()
    }


def candidate_tags(deployment: Deployment) -> list[str]:
    """The tags the pinned version's release may have."""
    if deployment.version is None:
        return []
    return [release.tag(deployment.app, deployment.version)]


def release_tag(deployment: Deployment, tags: set[str]) -> str | None:
    """The tag in `tags` of the pinned version's release; None when there's none."""
    return next((tag for tag in candidate_tags(deployment) if tag in tags), None)


def app_root(deployment: Deployment, apps: Mapping[str, str]) -> str:
    """The Deployment's app's project root; exits when the app is gone."""
    if deployment.app not in apps:
        sys.exit(f"{deployment.path}: {deployment.app} isn't an app")
    return apps[deployment.app]


def describe(
    deployment: Deployment, apps: Mapping[str, str], tasks: set[str], tags: set[str]
) -> dict[str, str | None]:
    """The Deployment as a workflow matrix entry: app, environment, version,
    tag, kind ("pulumi" or "pages") and the app's project root."""
    root = app_root(deployment, apps)
    return {
        "app": deployment.app,
        "environment": deployment.environment,
        "version": deployment.version,
        "tag": release_tag(deployment, tags),
        "kind": kind(root, tasks),
        "root": root,
    }


def release_tags(found: Iterable[Deployment]) -> set[str]:
    """The local tags, plus the origin's for any pin they miss."""
    tags = set(release.run("git", "tag", "--list").split())
    missing = [d for d in found if d.version is not None and release_tag(d, tags) is None]
    if not missing or "origin" not in release.run("git", "remote").split():
        return tags
    names = [f"refs/tags/{tag}" for d in missing for tag in candidate_tags(d)]
    refs = release.run("git", "ls-remote", "--tags", "--refs", "origin", *names).split()
    return tags | {ref.removeprefix("refs/tags/") for ref in refs[1::2]}


def secret_name_ok(name: str) -> bool:
    """Whether a secret may be named `name`: upper snake case, and none of
    the names the tooling sets itself (PATH, DEPLOY_*, FNOX_*)."""
    return (
        re.fullmatch(r"[A-Z][A-Z0-9_]*", name) is not None
        and name != "PATH"
        and not name.startswith(("DEPLOY_", "FNOX_"))
    )


def secrets_file_problems(text: str, app: str, previews: bool) -> list[str]:
    """What's wrong with a secrets file: anything but encrypted secrets in its profiles."""
    try:
        config = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        return [f"{SECRETS_FILE} isn't valid TOML: {error}"]
    lines = [
        f"{SECRETS_FILE} has `{key}` at the top level: only profiles `deploy` and"
        " `preview` may hold anything"
        for key in config
        if key != "profiles"
    ]
    profiles = config.get("profiles", {})
    if not isinstance(profiles, dict):
        return [*lines, f"{SECRETS_FILE}'s `profiles` must be a table"]
    for name, profile in profiles.items():
        if name not in PROFILES:
            lines.append(
                f"{SECRETS_FILE} has profile `{name}`: only `deploy` and `preview` are allowed"
            )
            continue
        where = f"{SECRETS_FILE}'s profile `{name}`"
        if not isinstance(profile, dict):
            lines.append(f"{where} must be a table")
            continue
        if name == "preview" and not previews:
            lines.append(
                f"{SECRETS_FILE} has profile `preview`, but {app} has no `preview` task,"
                " so no preview GitHub environment"
            )
        lines += [
            f"{where} has `{key}`: only `providers` and `secrets` are allowed"
            for key in profile
            if key not in ("providers", SECRETS_TABLE)
        ]
        providers = profile.get("providers", {})
        if not isinstance(providers, dict):
            lines.append(f"{where} `providers` must be a table")
            providers = {}
        for provider, settings in providers.items():
            if not isinstance(settings, dict):
                lines.append(f"{where} provider `{provider}` must be a table")
                continue
            if settings.get("type") != "age":
                lines.append(
                    f"{where} has provider `{provider}` of type `{settings.get('type')}`:"
                    " only age providers are allowed"
                )
                continue
            recipients = settings.get("recipients")
            if not (
                isinstance(recipients, list)
                and len(recipients) == 1
                and str(recipients[0]).startswith("age1pq1")
            ):
                lines.append(
                    f"{where} provider `{provider}` needs exactly one post-quantum"
                    " recipient (age1pq1…)"
                )
        secrets = profile.get(SECRETS_TABLE, {})
        if not isinstance(secrets, dict):
            lines.append(f"{where} `secrets` must be a table")
            secrets = {}
        for secret, settings in secrets.items():
            if not secret_name_ok(secret):
                lines.append(
                    f"{where} secret `{secret}` needs an upper snake case name that isn't"
                    " PATH and doesn't start with DEPLOY_ or FNOX_"
                )
            provider = settings.get("provider") if isinstance(settings, dict) else None
            value = settings.get("value") if isinstance(settings, dict) else None
            if (
                not isinstance(provider, str)
                or provider not in providers
                or not isinstance(value, str)
                or not value
                or set(settings) - {"provider", "value", "description"}
            ):
                lines.append(
                    f"{where} secret `{secret}` needs an age provider of its profile and"
                    " an encrypted `value`"
                )
    return lines


def problems(apps: Mapping[str, str], tasks: set[str]) -> list[str]:
    """What's wrong with environments/, one line each; empty when it's valid."""
    order = environment_order()
    found = deployments()
    lines = []
    tags: set[str] | None
    try:
        tags = release_tags(found)
    except subprocess.CalledProcessError as error:
        # Report this, not each pin: without the origin's tags, none can be checked.
        reason = next(iter(error.stderr.strip().splitlines()), "")
        lines.append(f"couldn't read origin's tags: {reason}")
        tags = None
    pinned = {
        tag: apps[d.app]
        for d in found
        if d.app in apps and tags is not None and (tag := release_tag(d, tags)) is not None
    }
    releases = released_tasks(pinned)
    for d in found:
        where = f"{d.path}: "
        if d.environment not in order:
            lines.append(f"{where}environment {d.environment} isn't in environments.toml's order")
            continue
        if d.app not in apps:
            lines.append(f"{where}{d.app} isn't an app")
            continue
        how = kind(apps[d.app], tasks)
        if how is None:
            lines.append(
                f"{where}{d.app} isn't deployable"
                " (it needs `preview` and `deploy` tasks, or a `pages` task)"
            )
            continue
        stack = f"Pulumi.{d.environment}.yaml"
        if how == "pulumi" and not (d.path / stack).exists():
            lines.append(f"{where}{stack} is missing")
        if (text := read(d.path / SECRETS_FILE)) is not None:
            previews = f"//{apps[d.app]}:preview" in tasks
            lines += [where + line for line in secrets_file_problems(text, d.app, previews)]
        if d.settings is None:
            lines.append(f"{where}deployment.toml is missing")
        if d.version is None or tags is None:
            continue
        tag = release_tag(d, tags)
        if tag is None:
            lines.append(
                f"{where}{d.app} {d.version} has no release tag ({release.tag(d.app, d.version)})"
            )
            continue
        released = releases[tag]
        if isinstance(released, str):
            lines.append(where + released)
        elif kind(apps[d.app], released) is None:
            lines.append(
                f"{where}{d.app} {d.version}'s release has no deploy tasks (preview and deploy,"
                " or pages): pin a newer release, or leave version out until one exists"
            )
    deployed = {d.app for d in found}
    needs = {"pulumi": "`preview` and `deploy` tasks", "pages": "a `pages` task"}
    for app, root in apps.items():
        how = kind(root, tasks)
        if how is not None and app not in deployed:
            lines.append(f"{root}: {app} has {needs[how]} but no Deployment in {ENVIRONMENTS}/")
    return lines


def check() -> None:
    lines = problems(release.find_apps(), release.task_names())
    for line in lines:
        print(line, file=sys.stderr)
    sys.exit(1 if lines else 0)


def matrix(found: Iterable[Deployment]) -> list[dict[str, str | None]]:
    """The Deployments as workflow matrix entries (see `describe`)."""
    found = list(found)
    apps, tasks = release.find_apps(), release.task_names()
    tags = release_tags(found)
    return [describe(d, apps, tasks, tags) for d in found]


def commit_deployments(ref: str) -> list[Deployment]:
    """The Deployments at commit `ref`; exits when the clone lacks it."""
    try:
        release.run("git", "cat-file", "-e", f"{ref}^{{commit}}")
    except subprocess.CalledProcessError:
        sys.exit(
            f"{ref} isn't a commit in this clone: check out with a fetch depth that"
            " reaches it (actions/checkout's fetch-depth: 0, or 2 for one commit)"
        )
    return deployments(ref)


def changed(before: str, after: str) -> None:
    """Emit, as `deployments`, each Deployment whose pin differs between two commits."""
    olds = [] if re.fullmatch("0+", before) else commit_deployments(before)
    pins = {(d.app, d.environment): d.version for d in olds}
    found = [
        d
        for d in commit_deployments(after)
        if d.version is not None and pins.get((d.app, d.environment)) != d.version
    ]
    release.emit("deployments", matrix(found))


def list_deployments(task: str | None) -> None:
    """Emit, as `deployments`, every pinned Deployment, or those whose app
    has `task`: an unpinned one has nothing deployed to run a task against."""
    found = [d for d in deployments() if d.version is not None]
    if task is not None:
        apps, tasks = release.find_apps(), release.task_names()
        found = [d for d in found if d.app in apps and f"//{apps[d.app]}:{task}" in tasks]
    release.emit("deployments", matrix(found))


def chain(app: str, ref: str) -> list[Deployment]:
    """The app's Deployments at `ref`, in environments.toml's order."""
    found = {d.environment: d for d in deployments(ref) if d.app == app}
    return [found[e] for e in environment_order(ref) if e in found]


def fetch_main() -> str:
    """The origin's main, fetched: Deploy pull requests start from it."""
    release.run("git", "fetch", "-q", "origin", MAIN)
    return release.run("git", "rev-parse", "FETCH_HEAD").strip()


def notes(app: str, root: str, pin: str | None, version: str, ref: str) -> str:
    """The changelog sections after `pin` up to `version`, newest first.

    Capped at about NOTES_LIMIT characters, then a link to the rest.
    """
    parts: list[str] = []
    for heading, body in release.changelog_sections(read(Path(root) / "CHANGELOG.md", ref) or ""):
        if pin is not None and release.heads_release(heading, app, pin):
            break
        if not parts and not release.heads_release(heading, app, version):
            continue
        part = f"## {heading}\n\n{body.strip()}\n"
        if parts and sum(len(p) + 1 for p in parts) + len(part) > NOTES_LIMIT:
            url = (
                f"https://github.com/{release.repository()}/blob/"
                f"{release.tag(app, version)}/{root}/CHANGELOG.md"
            )
            parts.append(f"Older releases are in [{app}'s changelog]({url}).\n")
            break
        parts.append(part)
    if not parts:
        sys.exit(f"{app}'s changelog has no section for {version} after {pin}")
    return "\n".join(parts)


def identity() -> dict[str, str]:
    """The committer to use: git's own when configured, else the bot."""
    try:
        release.run("git", "config", "user.email")
        return {}
    except subprocess.CalledProcessError:
        return BOT


def with_version(path: Path, text: str, version: str) -> str:
    """deployment.toml's `text` with its top-level `version` set, nothing else changed.

    An unpinned file gets the line under its opening comment, when that comment
    is about the file, otherwise at the top.
    """
    line = f'version = "{version}"'
    table = re.search(r"^[ \t]*\[", text, flags=re.M)
    end = len(text) if table is None else table.start()
    top, found = re.subn(
        r"""^[ \t]*version[ \t]*=[ \t]*(?:"[^"\n]*"|'[^'\n]*')([ \t]*#.*)?$""",
        lambda m: line + (m[1] or ""),
        text[:end],
        count=1,
        flags=re.M,
    )
    if found:
        text = top + text[end:]
    else:
        comment = re.match(r"(?:[ \t]*#[^\n]*(?:\n|\Z))*", text)
        block = comment[0] if comment else ""
        if block and re.match(r"[ \t]*(?:\n|\[|\Z)", text[len(block) :]):
            text = block + ("" if block.endswith("\n") else "\n") + f"{line}\n" + text[len(block) :]
        else:
            text = f"{line}\n{text}"
    try:
        written = tomllib.loads(text).get("version")
    except tomllib.TOMLDecodeError:
        written = None
    if written != version:
        sys.exit(
            f"{path}: couldn't pin {version} safely: make its top-level version"
            ' a line of its own, version = "<version>"'
        )
    return text


def pin_commit(deployment: Deployment, version: str, base: str, message: str) -> str:
    """A commit on `base` that changes only the Deployment's top-level
    `version` (see `with_version`)."""
    path = deployment.path / "deployment.toml"
    text = with_version(path, read(path, base) or "", version)
    with tempfile.TemporaryDirectory() as tmp:
        # A throwaway index, so the working tree and its index stay as they are.
        env = {"GIT_INDEX_FILE": str(Path(tmp) / "index"), **identity()}
        (Path(tmp) / "deployment.toml").write_text(text)
        blob = release.run("git", "hash-object", "-w", str(Path(tmp) / "deployment.toml")).strip()
        release.run("git", "read-tree", base, env=env)
        release.run("git", "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
        tree = release.run("git", "write-tree", env=env).strip()
        return release.run("git", "commit-tree", tree, "-p", base, "-m", message, env=env).strip()


def push_env(url: str, token: str) -> dict[str, str]:
    """git's environment for pushing to `url` as `token`.

    A URL-keyed header in environment config, so the token is in no command line
    and outranks actions/checkout's host-wide header.
    """
    n = int(os.environ.get("GIT_CONFIG_COUNT") or 0)
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {
        "GIT_CONFIG_COUNT": str(n + 1),
        f"GIT_CONFIG_KEY_{n}": f"http.{url}.extraheader",
        f"GIT_CONFIG_VALUE_{n}": f"AUTHORIZATION: basic {basic}",
    }


def origin_env() -> dict[str, str]:
    """git's environment for talking to origin: as GH_TOKEN when it's set,
    else with origin's own credentials (none, for a public repository)."""
    if token := os.environ.get("GH_TOKEN"):
        return push_env(release.run("git", "remote", "get-url", "origin").strip(), token)
    return {}


def push(commit: str, branch: str) -> None:
    """Force-push `commit` to origin's `branch`: as GH_TOKEN when it's set,
    else with origin's own credentials."""
    env = origin_env()
    try:
        release.run(
            "git", "push", "-q", "--force", "origin", f"{commit}:refs/heads/{branch}", env=env
        )
    except subprocess.CalledProcessError as error:
        # git's own message: it never includes the header.
        sys.exit(f"couldn't push {branch} to origin: {error.stderr.strip()}")


def github(path: str, body: Mapping[str, Any] | None = None, method: str | None = None) -> Any:
    """Call GitHub's API through gh: GET, or POST with `body`, unless `method`
    says otherwise. None for no content or a GET's 404; a write's 404 raises."""
    method = method or ("GET" if body is None else "POST")
    data = "" if body is None else json.dumps(body)
    args = ("api", "--method", method, path, *(("--input", "-") if data else ()))
    try:
        text = release.gh(*args, input=data)
    except subprocess.CalledProcessError as error:
        if method == "GET" and "(HTTP 404)" in error.stderr:
            return None
        raise
    return json.loads(text) if text.strip() else None


def graphql(query: str, **variables: str) -> Any:
    answer = github("/graphql", {"query": query, "variables": variables})
    if errors := answer.get("errors"):
        sys.exit("GitHub: " + "; ".join(error["message"] for error in errors))
    return answer["data"]


def pull_request(branch: str, title: str, body: str) -> tuple[Mapping[str, Any], bool]:
    """Open the branch's pull request into main, or update the open one; the
    pull request, and whether it was already open."""
    repo = release.repository()
    owner = repo.split("/")[0]
    found = github(f"/repos/{repo}/pulls?head={owner}:{branch}&base={MAIN}&state=open")
    if found:
        graphql(UPDATE_PULL_REQUEST, id=found[0]["node_id"], title=title, body=body)
        return found[0], True
    opened = github(
        f"/repos/{repo}/pulls", {"title": title, "head": branch, "base": MAIN, "body": body}
    )
    return opened, False


def has_auto_merge(node_id: str) -> bool:
    return graphql(AUTO_MERGE_REQUEST, id=node_id)["node"]["autoMergeRequest"] is not None


def propose(
    deployment: Deployment, version: str, base: str, config: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Open or update the Deployment's Deploy pull request for `version`.

    None when the pin is already `version` or newer.
    """
    app, environment, pinned = deployment.app, deployment.environment, deployment.version
    if pinned is not None and version_key(pinned) >= version_key(version):
        newer = "" if version_key(pinned) == version_key(version) else f", newer than {version}"
        print(f"{app} is already at {pinned} in {environment}{newer}", file=sys.stderr)
        return None
    title = f"chore(deploy): {app} v{version} to {environment}"
    body = notes(app, app_root(deployment, release.find_apps()), pinned, version, base)
    branch = f"deploy/{environment}/{app}"
    push(pin_commit(deployment, version, base, title), branch)
    pull, existed = pull_request(branch, title, body)
    if auto_merge(deployment, config):
        graphql(ENABLE_AUTO_MERGE, id=pull["node_id"])
    elif existed and has_auto_merge(pull["node_id"]):
        graphql(DISABLE_AUTO_MERGE, id=pull["node_id"])
    return {"number": pull["number"], "url": pull["html_url"]}


def open_pull_request(app: str, version: str) -> None:
    """Propose `version` to the first environment in the app's Chain; emit the
    pull request as `pull_request` (null when there's nothing to do)."""
    base = fetch_main()
    found = chain(app, base)
    if not found:
        print(f"{app} has no Deployment: nothing to open", file=sys.stderr)
        release.emit("pull_request", None)
        return
    release.emit("pull_request", propose(found[0], version, base, environments(base)))


def promote(app: str, environment: str, version: str) -> None:
    """Propose `version`, deployed to `environment`, to the next environment; emit it.

    Null at the end of the Chain, or when main's pin has since changed.
    """
    base = fetch_main()
    found = chain(app, base)
    names = [d.environment for d in found]
    if environment not in names:
        sys.exit(f"{app} has no Deployment in {environment}")
    index = names.index(environment)
    if index + 1 == len(found):
        print(f"{environment} ends {app}'s Chain: nothing to promote", file=sys.stderr)
        release.emit("pull_request", None)
        return
    if found[index].version is None:
        print(
            f"{app} has no release pinned in {environment} now, not {version}: not promoting it",
            file=sys.stderr,
        )
        release.emit("pull_request", None)
        return
    if found[index].version != version:
        print(
            f"{app} is now at {found[index].version} in {environment}, not {version}:"
            " not promoting it",
            file=sys.stderr,
        )
        release.emit("pull_request", None)
        return
    release.emit("pull_request", propose(found[index + 1], version, base, environments(base)))


def checkout(tag: str, directory: Path) -> None:
    """Fetch release `tag` and add a detached worktree of it at `directory`.

    The token goes through git's environment, so the worktree's tasks can't read it.
    """
    try:
        fetch_tags([tag])
    except subprocess.CalledProcessError as error:
        sys.exit(f"couldn't fetch {tag} from origin: {error.stderr.strip()}")
    release.run("git", "worktree", "add", "-q", "--detach", str(directory), f"refs/tags/{tag}")


def task_command(root: str, task: str) -> list[str]:
    return ["mise", "run", f"//{root}:{task}"]


def decrypt(path: Path, profile: str, key: str, setup: str) -> dict[str, str]:
    """The secrets of `profile` in the file at `path`, decrypted with `key`.

    Ignores global fnox config, and fails rather than export nothing. Errors
    mask the key.
    """
    with tempfile.TemporaryDirectory() as empty:
        result = subprocess.run(
            ["fnox", "-c", str(path), "-P", profile, "export", "-f", "json", "--all"],
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "FNOX_AGE_KEY": key,
                "FNOX_CONFIG_DIR": empty,
                "FNOX_IF_MISSING": "error",
                "FNOX_NON_INTERACTIVE": "true",
                "NO_COLOR": "1",
            },
        )
    if result.returncode != 0:
        # fnox names what failed; mask the key in case it quotes it.
        sys.exit(
            f"couldn't decrypt {path}'s {profile} secrets:\n{masker([key])(result.stderr.strip())}"
            f"\nif the key and the secrets file don't match, rerun `{setup} --new-keys`"
            " and merge its file change"
        )
    return json.loads(result.stdout)["secrets"]


def deployment_secrets(app: str, environment: str, profile: str, directory: Path) -> dict[str, str]:
    """The Deployment's secrets for `profile`, decrypted with $FNOX_AGE_KEY.

    Empty without any secrets, when no key is needed.
    """
    path = directory / SECRETS_FILE
    text = read(path)
    if text is None:
        return {}
    try:
        config = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        sys.exit(f"{path} isn't valid TOML: {error}")
    profiles = config.get("profiles", {})
    settings = profiles.get(profile, {}) if isinstance(profiles, dict) else None
    secrets = settings.get(SECRETS_TABLE, {}) if isinstance(settings, dict) else None
    if not isinstance(secrets, dict):
        sys.exit(f"{path} isn't a valid secrets file; run `mise run //deploy:check`")
    if not secrets:
        return {}
    key = os.environ.get("FNOX_AGE_KEY", "")
    setup = f"mise run //deploy:setup -- {environment} {app}"
    if not key.strip():
        github_environment = f"{app}-{environment}" + ("-preview" if profile == "preview" else "")
        sys.exit(f"{github_environment} has no FNOX_AGE_KEY; run `{setup}`")
    return decrypt(path, profile, key, setup)


MASK = "***"


def masker(secrets: Iterable[str]) -> Any:
    """A function masking each secret, longest first, and each line of multi-line ones."""
    values = {part for value in secrets for part in (value, *value.splitlines()) if part.strip()}
    ordered = sorted(values, key=len, reverse=True)

    def mask(line: str) -> str:
        for value in ordered:
            line = line.replace(value, MASK)
        return line

    return mask


def write_log(log: Path, output: str, code: int) -> None:
    """`run --log`'s directory: the output, and how the task ended."""
    log.mkdir(parents=True, exist_ok=True)
    (log / "output.log").write_text(output)
    (log / "outcome").write_text(("success" if code == 0 else "failure") + "\n")


def tee(
    command: list[str],
    env: Mapping[str, str],
    cwd: Path,
    log: Path | None,
    secrets: Iterable[str],
) -> int:
    """Run `command`, its output masked to stdout and `log`; its exit code.

    Masks itself: Actions doesn't know these secrets, and registering them would
    print them.
    """
    mask = masker(secrets)
    lines = []
    with subprocess.Popen(
        command,
        env=env,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    ) as process:
        assert process.stdout is not None
        for line in process.stdout:
            masked = mask(line)
            sys.stdout.write(masked)
            sys.stdout.flush()
            lines.append(masked)
    if log is not None:
        write_log(log, "".join(lines), process.returncode)
    return process.returncode


def run_task(
    app: str,
    environment: str,
    task: str,
    secrets: str | None = None,
    log: Path | None = None,
    if_present: bool = False,
    checkout: Path | None = None,
) -> None:
    """Run the app's task for the environment, and exit as it does.

    The task gets DEPLOY_* variables and, with `secrets`, that profile's
    secrets as variables, masked in its output. Not FNOX_AGE_KEY or PYTHONPATH.

    `checkout` runs the task from a release's worktree. `log` also writes its
    output and outcome there for `comment`. `if_present` passes without the task.
    """
    deployment_dir = (ENVIRONMENTS / environment / app).resolve()
    where = Path.cwd() if checkout is None else checkout
    os.chdir(where)
    place = "" if checkout is None else f" in {checkout}"

    def fail(message: str) -> None:
        if log is not None:
            write_log(log, message + "\n", 1)
        sys.exit(message)

    apps = release.find_apps()
    if app not in apps:
        fail(f"{app} isn't an app{place}")
    if f"//{apps[app]}:{task}" not in release.task_names():
        if if_present:
            print(f"{app} has no {task} task{place}: nothing to run", file=sys.stderr)
            sys.exit(0)
        if checkout is not None:
            fail(f"{app} has no {task} task{place}: is its release too old to deploy?")
    found: dict[str, str] = {}
    if secrets is not None:
        try:
            found = deployment_secrets(app, environment, secrets, deployment_dir)
        except SystemExit as error:
            # In the log too, so a preview's comment says why it failed.
            fail(str(error.code))
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("FNOX_AGE_KEY", None)
    env.update(found)
    env.update(
        {
            "DEPLOY_ENVIRONMENT": environment,
            "DEPLOY_GITHUB_ENVIRONMENT": f"{app}-{environment}",
            "DEPLOY_PREVIEW_GITHUB_ENVIRONMENT": f"{app}-{environment}-preview",
            "DEPLOY_DEPLOYMENT_DIR": str(deployment_dir),
        }
    )
    command = task_command(apps[app], task)
    if log is None and not found:
        sys.exit(subprocess.run(command, env=env, cwd=where).returncode)
    sys.exit(tee(command, env, where, log, found.values()))


# GitHub allows 65,536 characters per comment; leave room for the rest.
MAX_LOG = 60_000
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def run_url() -> str:
    """This workflow run's page, from the variables Actions sets."""
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    return f"{server}/{release.repository()}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"


def every_page(path: str) -> list[Any]:
    """Every item of a paged GitHub list, `path` having a query already."""
    items: list[Any] = []
    page = 1
    while batch := github(f"{path}&per_page=100&page={page}"):
        items.extend(batch)
        page += 1
    return items


def read_or(path: Path, default: str) -> str:
    return path.read_text(errors="replace") if path.is_file() else default


def comment(app: str, environment: str, number: int, log: Path) -> None:
    """Post or update the Deployment's preview comment on pull request `number`; emit it."""
    repo = release.repository()
    marker = f"<!-- deploy preview: {app}/{environment} -->"
    outcome = read_or(log / "outcome", "failure").strip()
    text = ANSI.sub("", read_or(log / "output.log", ""))
    if len(text) > MAX_LOG:
        text = "[... the start is cut: see the run for the whole output]\n" + text[-MAX_LOG:]
    fence = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", text)), default=0))
    body = (
        f"{marker}\n### Preview of {app} in {environment}: {outcome}\n\n"
        f"<details><summary>Output</summary>\n\n{fence}text\n{text.rstrip()}\n{fence}\n\n"
        f"</details>\n\n[The run]({run_url()})\n"
    )
    comments = every_page(f"/repos/{repo}/issues/{number}/comments?sort=created")
    mine = next((c for c in comments if c["body"].startswith(marker)), None)
    if mine is None:
        posted = github(f"/repos/{repo}/issues/{number}/comments", {"body": body})
    else:
        posted = github(
            f"/repos/{repo}/issues/comments/{mine['id']}", {"body": body}, method="PATCH"
        )
    release.emit("comment", {"id": posted["id"], "url": posted["html_url"]})


def issue(kind: str, app: str, environment: str, version: str) -> None:
    """Open an issue about the Deployment, or comment on the open one; emit it.

    `kind` is the stage that failed: `deploy`, `smoke`, `promote` or `drift`.
    """
    repo = release.repository()
    run = f"see [the run]({run_url()})"
    if kind == "deploy":
        title = f"Deploy failed: {app} v{version} to {environment}"
        text = f"Deploying {app} v{version} to {environment} failed: {run}."
    elif kind == "smoke":
        title = f"Smoke check failed: {app} v{version} in {environment}"
        text = f"{app} v{version} deployed to {environment}, but its smoke check failed: {run}."
    elif kind == "promote":
        title = f"Promote failed: {app} v{version} from {environment}"
        text = (
            f"{app} v{version} deployed to {environment}, but opening its Deploy pull request"
            f" for the next environment failed: {run}."
        )
    else:
        title = f"Drift check failed: {app} in {environment}"
        text = (
            f"{app}'s live state in {environment} (v{version}) differs from its stack,"
            f" or the check couldn't run: {run}."
        )
    found = every_page(f"/repos/{repo}/issues?state=open")
    same = next((i for i in found if i["title"] == title and "pull_request" not in i), None)
    if same is None:
        made = github(f"/repos/{repo}/issues", {"title": title, "body": text})
    else:
        github(f"/repos/{repo}/issues/{same['number']}/comments", {"body": text})
        made = same
    release.emit("issue", {"number": made["number"], "url": made["html_url"]})


def github_environments(app: str, environment: str) -> tuple[str, str]:
    """The Deployment's GitHub environments: deploy, then preview (and drift)."""
    return f"{app}-{environment}", f"{app}-{environment}-preview"


BRANCHES_ONLY = {"protected_branches": False, "custom_branch_policies": True}


def apply_github_environment(repo: str, name: str, branches: list[str] | None) -> None:
    """Create or update GitHub environment `name` so that only `branches` may
    deploy from it, or any branch when None. Changes only what differs."""
    path = f"/repos/{repo}/environments/{urllib.parse.quote(name, safe='')}"
    policy = None if branches is None else BRANCHES_ONLY
    current = github(path)
    if current is None or current.get("deployment_branch_policy") != policy:
        # The PUT resets anything it leaves out, such as required reviewers.
        github(path, {"deployment_branch_policy": policy}, method="PUT")
        print(f"{name}: {'created' if current is None else 'set its branch policy'}")
    if branches is None:
        return
    policies = github(f"{path}/deployment-branch-policies?per_page=100")["branch_policies"]
    have = {p["name"] for p in policies if p["type"] == "branch"}
    for branch in branches:
        if branch not in have:
            github(f"{path}/deployment-branch-policies", {"name": branch, "type": "branch"})
            print(f"{name}: allowed branch {branch}")
    for p in policies:
        if p["type"] != "branch" or p["name"] not in branches:
            github(f"{path}/deployment-branch-policies/{p['id']}", method="DELETE")
            print(f"{name}: removed {p['type']} {p['name']}")


AGE_KEY = "FNOX_AGE_KEY"


def read_secrets_file(path: Path) -> dict[str, Any]:
    """The secrets file at `path`, parsed; empty when there's none. Exits
    when it isn't TOML, or its profiles, providers or secrets aren't tables."""
    text = read(path)
    if text is None:
        return {}
    try:
        config = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        config = {"profiles": None}
    profiles = config.get("profiles", {})
    if not (
        isinstance(profiles, dict)
        and all(
            isinstance(profile, dict)
            and isinstance(profile.get("providers", {}), dict)
            and all(isinstance(p, dict) for p in profile.get("providers", {}).values())
            and isinstance(profile.get(SECRETS_TABLE, {}), dict)
            for profile in profiles.values()
        )
    ):
        sys.exit(f"{path} isn't a valid secrets file; run `mise run //deploy:check`")
    return config


def recipient(config: Mapping[str, Any], profile: str) -> str | None:
    """The age recipient of `profile` in a secrets file's `config`
    (from `read_secrets_file`), if any."""
    providers = config.get("profiles", {}).get(profile, {}).get("providers", {})
    found = [
        r
        for provider in providers.values()
        if isinstance(provider.get("recipients"), list)
        for r in provider["recipients"]
    ]
    return found[0] if found else None


def has_age_key(repo: str, github_environment: str) -> bool:
    """Whether the GitHub environment has an FNOX_AGE_KEY secret."""
    name = urllib.parse.quote(github_environment, safe="")
    return github(f"/repos/{repo}/environments/{name}/secrets/{AGE_KEY}") is not None


def new_identity() -> str:
    """A new post-quantum age identity, its secret key line only. Only through pipes."""
    lines = release.run("age-keygen").splitlines()
    return next(line for line in lines if line.startswith("AGE-SECRET-KEY-"))


def public_key(identity: str) -> str:
    """The age public key of `identity`, through standard input."""
    return subprocess.run(
        ["age-keygen", "-y"], input=identity, capture_output=True, text=True, check=True
    ).stdout.strip()


def save_age_key(repo: str, github_environment: str, identity: str, public: str) -> None:
    """Save the identity in 1Password ($DEPLOY_OP_VAULT), then as FNOX_AGE_KEY.

    Through standard input only; `op` echoes, so its output is hidden.
    """
    vault = os.environ["DEPLOY_OP_VAULT"]
    today = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d")
    title = f"{repo} {github_environment} {AGE_KEY} {today} {public.removeprefix('age1pq1')[:12]}"
    item = {
        "title": title,
        "category": "PASSWORD",
        "fields": [
            {
                "id": "password",
                "type": "CONCEALED",
                "purpose": "PASSWORD",
                "label": "password",
                "value": identity,
            },
            {
                "id": "notesPlain",
                "type": "STRING",
                "purpose": "NOTES",
                "label": "notesPlain",
                "value": f"The age identity in GitHub environment {github_environment}'s"
                f" {AGE_KEY}, made {today}. Its public key: {public}. Each new key gets"
                " an item of its own, so older ones may remain: the current one is the"
                " item whose public key matches the recipient for this GitHub"
                " environment in the Deployment's secrets file on main.",
            },
        ],
    }
    saved = subprocess.run(
        ["op", "item", "create", "--vault", vault, "-"],
        input=json.dumps(item),
        text=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if saved.returncode != 0:
        sys.exit(
            f"couldn't save {title} in 1Password vault {vault}: `op item create` exited"
            f" {saved.returncode} (its output is hidden, as it may hold the key);"
            " check `op whoami` and the vault's name"
        )
    stored = subprocess.run(
        ["gh", "secret", "set", AGE_KEY, "--env", github_environment, "--repo", repo],
        input=identity,
        text=True,
        stdout=subprocess.DEVNULL,
    )
    if stored.returncode != 0:
        sys.exit(f"couldn't set {github_environment}'s {AGE_KEY} with `gh secret set`")


def toml_key(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else json.dumps(name)


def render_fnox_config(profiles: Mapping[str, Any]) -> str:
    """A secrets file holding `profiles`, in the shape `check` allows."""
    parts = [
        "# This Deployment's secrets, age-encrypted, one profile per GitHub\n"
        "# environment: `deploy` and `preview`. Each recipient is the public half of\n"
        f"# that environment's {AGE_KEY}. Written by `mise run //deploy:setup`.\n"
    ]
    for name in PROFILES:
        if name not in profiles:
            continue
        for provider, settings in profiles[name].get("providers", {}).items():
            recipients = ", ".join(json.dumps(r) for r in settings["recipients"])
            parts.append(
                f"[profiles.{name}.providers.{toml_key(provider)}]\n"
                f'type = "age"\nrecipients = [{recipients}]\n'
            )
        # Only ciphertext: each value is age-encrypted to the recipient.
        if encrypted := profiles[name].get(SECRETS_TABLE):
            lines = [
                f"{toml_key(variable)} = {{ "
                + ", ".join(f"{key} = {json.dumps(value)}" for key, value in fields.items())
                + " }"
                for variable, fields in encrypted.items()
            ]
            parts.append(f"[profiles.{name}.{SECRETS_TABLE}]\n" + "\n".join(lines) + "\n")
    return "\n".join(parts)


def secrets_file_path(app: str, environment: str) -> Path:
    return (ENVIRONMENTS / environment / app / SECRETS_FILE).resolve()


def missing_age_keys(
    repo: str, app: str, environment: str, previews: bool, new_keys: bool = False
) -> list[str]:
    """The profiles needing a new key pair: all with `new_keys`, else those
    missing a recipient or FNOX_AGE_KEY.
    """
    config = read_secrets_file(secrets_file_path(app, environment))
    names = dict(zip(PROFILES, github_environments(app, environment), strict=True))
    needed = [
        profile
        for profile in PROFILES
        if (profile == "deploy" or previews)
        and (
            new_keys or recipient(config, profile) is None or not has_age_key(repo, names[profile])
        )
    ]
    if needed and not os.environ.get("DEPLOY_OP_VAULT"):
        sys.exit(
            f"set DEPLOY_OP_VAULT to the 1Password vault for the new {AGE_KEY} of "
            + " and ".join(names[profile] for profile in needed)
        )
    return needed


def set_up_age_keys(repo: str, app: str, environment: str, needed: list[str]) -> Path:
    """Give each profile in `needed` a new key pair; the secrets file's path.

    Drops the profile's old secrets for the app's setup to write again.
    """
    path = secrets_file_path(app, environment)
    config = read_secrets_file(path)
    names = dict(zip(PROFILES, github_environments(app, environment), strict=True))
    for profile in PROFILES:
        if profile not in needed:
            if recipient(config, profile) is not None:
                print(f"{names[profile]}: kept its {AGE_KEY}")
            continue
        identity = new_identity()
        public = public_key(identity)
        save_age_key(repo, names[profile], identity, public)
        config.setdefault("profiles", {})[profile] = {
            "providers": {"age": {"type": "age", "recipients": [public]}}
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_fnox_config(config["profiles"]))
        print(f"{names[profile]}: new {AGE_KEY}, with its public key in {path.name}")
    return path


def setup(environment: str, app: str, new_keys: bool = False) -> None:
    """Prepare a Deployment: its GitHub environments, FNOX_AGE_KEYs if the app
    has a `setup` task, then that task. Exits as the task does.

    Local only, safe to rerun, and never prints a private key. `new_keys`
    replaces every key.
    """
    config = environments()
    if environment not in config["order"]:
        sys.exit(f"environment {environment} isn't in environments.toml's order")
    apps = release.find_apps()
    if app not in apps:
        sys.exit(f"{app} isn't an app")
    root = apps[app]
    tasks = release.task_names()
    if kind(root, tasks) is None:
        sys.exit(
            f"{app} isn't deployable (it needs `preview` and `deploy` tasks, or a `pages` task)"
        )
    if "GH_TOKEN" not in os.environ:
        os.environ["GH_TOKEN"] = release.run("gh", "auth", "token").strip()
    branches = config.get(environment, {}).get("branches")
    if branches == []:
        sys.exit(
            f"{environment}'s `branches` in environments.toml is empty, so no branch could"
            " deploy: list at least one, or remove the key to let any branch deploy"
        )
    repo = release.repository()
    previews = f"//{root}:preview" in tasks
    has_setup = f"//{root}:setup" in tasks
    # Before any change, so a missing vault changes nothing.
    needed = missing_age_keys(repo, app, environment, previews, new_keys) if has_setup else []
    deploy, preview = github_environments(app, environment)
    apply_github_environment(repo, deploy, branches)
    if previews:
        apply_github_environment(repo, preview, None)
    if has_setup:
        path = set_up_age_keys(repo, app, environment, needed)
        os.environ["DEPLOY_FNOX_CONFIG"] = str(path)
        run_task(app, environment, "setup")


def absolute(path: str) -> Path:
    """A path argument, absolute before `main` moves to the repository's root."""
    return Path(path).resolve()


def parser() -> argparse.ArgumentParser:
    """The command line: one subcommand each, whose `run` takes the parsed arguments."""
    cli = argparse.ArgumentParser(
        prog="deploy.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = cli.add_subparsers(metavar="command", required=True)
    commands.add_parser(
        "check", help="fail, naming each problem, if environments/ isn't valid"
    ).set_defaults(run=lambda args: check())
    command = commands.add_parser(
        "changed", help="list the Deployments whose pin changed between two commits"
    )
    command.add_argument("before")
    command.add_argument("after")
    command.set_defaults(run=lambda args: changed(args.before, args.after))
    command = commands.add_parser(
        "list", help="list every Deployment, or those whose app has a task"
    )
    command.add_argument("--task", help="only Deployments whose app has this task")
    command.set_defaults(run=lambda args: list_deployments(args.task))
    command = commands.add_parser(
        "open", help="open a Deploy pull request for a release, to the app's first environment"
    )
    command.add_argument("app")
    command.add_argument("version")
    command.set_defaults(run=lambda args: open_pull_request(args.app, args.version))
    command = commands.add_parser(
        "promote",
        help="open a Deploy pull request for the next environment in the app's Chain,"
        " once a version has deployed to one",
    )
    command.add_argument("app")
    command.add_argument("environment", help="the environment the version deployed to")
    command.add_argument("version", help="the version deployed and checked there")
    command.set_defaults(run=lambda args: promote(args.app, args.environment, args.version))
    command = commands.add_parser(
        "checkout", help="fetch a release's tag and add a worktree of it, for run --checkout"
    )
    command.add_argument("tag")
    command.add_argument("directory", type=absolute)
    command.set_defaults(run=lambda args: checkout(args.tag, args.directory))
    command = commands.add_parser(
        "run", help="run an app's task for an environment, with its Deployment's secrets"
    )
    command.add_argument("app")
    command.add_argument("environment")
    command.add_argument("task")
    command.add_argument(
        "--checkout",
        type=absolute,
        help="find and run the task in this checkout (a release's worktree)",
    )
    command.add_argument(
        "--secrets",
        choices=PROFILES,
        help="export this profile's secrets from the Deployment's secrets file,"
        " decrypted with $FNOX_AGE_KEY",
    )
    command.add_argument(
        "--log",
        type=absolute,
        help="also write the task's output, secrets masked, and outcome to this directory",
    )
    command.add_argument(
        "--if-present",
        action="store_true",
        help="pass, running nothing, if the app has no such task",
    )
    command.set_defaults(
        run=lambda args: run_task(
            args.app,
            args.environment,
            args.task,
            secrets=args.secrets,
            log=args.log,
            if_present=args.if_present,
            checkout=args.checkout,
        )
    )
    command = commands.add_parser(
        "comment",
        help="post a Deployment's preview on its pull request, or update the earlier one",
    )
    command.add_argument("app")
    command.add_argument("environment")
    command.add_argument("pull_request", type=int)
    command.add_argument("log", type=absolute, help="the preview's directory, from run --log")
    command.set_defaults(
        run=lambda args: comment(args.app, args.environment, args.pull_request, args.log)
    )
    command = commands.add_parser(
        "issue",
        help="open an issue about a failed stage or drift, or comment on the open one",
    )
    command.add_argument("kind", choices=["deploy", "smoke", "promote", "drift"])
    command.add_argument("app")
    command.add_argument("environment")
    command.add_argument("version")
    command.set_defaults(
        run=lambda args: issue(args.kind, args.app, args.environment, args.version)
    )
    command = commands.add_parser(
        "setup",
        help="create or update a Deployment's GitHub environments, then run the app's `setup` task",
    )
    command.add_argument("environment")
    command.add_argument("app")
    command.add_argument(
        "--new-keys",
        action="store_true",
        help="replace every FNOX_AGE_KEY, even ones the file and GitHub both have"
        " (after a suspected leak, or a lost key)",
    )
    command.set_defaults(run=lambda args: setup(args.environment, args.app, args.new_keys))
    return cli


def main() -> None:
    args = parser().parse_args()
    os.chdir(release.run("git", "rev-parse", "--show-toplevel").strip())
    args.run(args)


if __name__ == "__main__":
    main()
