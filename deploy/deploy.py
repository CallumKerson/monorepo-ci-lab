"""Deploy the monorepo's apps through Deploy pull requests, one environment
at a time, by convention only (docs/CONTRIBUTING.md, Deployments). The
commands and their arguments are the `//deploy:*` tasks in mise; those that
feed a workflow also write their JSON to $GITHUB_OUTPUT.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Generator, Iterable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from subprocess import PIPE, STDOUT
from typing import Any

import release_conventions as conventions

ENVIRONMENTS = Path("environments")
# What makes an app deployable (App.kind), as messages say it.
DEPLOY_TASKS = "`preview` and `deploy` tasks, or a `pages` task"
ORDER_FILE = ENVIRONMENTS / "environments.toml"
SECRETS_FILE = "fnox.toml"
# One per GitHub environment of a Deployment.
PROFILES = ("deploy", "preview")
MAIN = "main"
# Release notes in a Deploy pull request; GitHub allows 65,536 characters.
NOTES_LIMIT = 50_000
# Commits pins when git has no identity, as in CI.
BOT = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")
# git's only credential helper is gh's: as GH_TOKEN when it's set, else gh's login.
GH_CREDENTIALS = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")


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
    """A key that orders versions as semver does, ignoring build metadata."""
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
        return conventions.run("git", "show", f"{ref}:{path}")
    except subprocess.CalledProcessError:
        return None


def environments(ref: str | None = None) -> dict[str, Any]:
    """environments.toml: the `order`, and each environment's defaults."""
    return tomllib.loads(read(ORDER_FILE, ref) or "")


def deployments(ref: str | None = None) -> list[Deployment]:
    """Every directory environments/<environment>/<app>/, from the working tree
    or commit `ref`; exits when the clone lacks it."""
    if ref is None:
        paths = [path for path in ENVIRONMENTS.glob("*/*/") if path.is_dir()]
    elif subprocess.run(["git", "cat-file", "-e", f"{ref}^{{commit}}"], stderr=PIPE).returncode:
        sys.exit(
            f"{ref} isn't a commit in this clone: check out with a fetch depth that"
            " reaches it (actions/checkout's fetch-depth: 0, or 2 for one commit)"
        )
    else:
        files = conventions.run(
            "git", "ls-tree", "-r", "--name-only", ref, "--", f"{ENVIRONMENTS}/"
        )
        paths = {Path(*Path(f).parts[:3]) for f in files.splitlines() if len(Path(f).parts) > 3}
    texts = {path: read(path / "deployment.toml", ref) for path in sorted(paths)}
    settings = {path: None if t is None else tomllib.loads(t) for path, t in texts.items()}
    return [Deployment(path.name, path.parent.name, s) for path, s in settings.items()]


def auto_merge(deployment: Deployment, config: Mapping[str, Any]) -> bool:
    """Whether the Deployment's pull requests merge themselves."""
    defaults = config.get(deployment.environment, {})
    return bool({**defaults, **(deployment.settings or {})}.get("auto_merge", False))


def first_line(text: str | None) -> str:
    return next(iter((text or "").strip().splitlines()), "")


@contextmanager
def worktree(ref: str) -> Generator[Path]:
    """A temporary detached worktree of `ref`, removed afterwards."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp).resolve() / "tree"
        conventions.run("git", "worktree", "add", "-q", "--detach", str(tree), ref)
        try:
            yield tree
        finally:
            conventions.run("git", "worktree", "remove", "--force", str(tree))


def fetch_tags(tags: Iterable[str]) -> None:
    """Fetch `tags` from origin in one call, keeping a shallow clone shallow."""
    shallow = conventions.run("git", "rev-parse", "--is-shallow-repository").strip() == "true"
    depth = ["--depth", "1"] if shallow else []
    refs = [f"+refs/tags/{tag}:refs/tags/{tag}" for tag in tags]
    conventions.run("git", *GH_CREDENTIALS, "fetch", "-q", "--no-tags", *depth, "origin", *refs)


def released_tasks(tags: Iterable[str]) -> dict[str, set[str] | str]:
    """Each release's tasks, as mise lists them at its tag, or why it couldn't."""
    tags = sorted(set(tags))
    reason = "it isn't there after fetching"
    if missing := [tag for tag in tags if conventions.tag_commit(tag) is None]:
        try:
            fetch_tags(missing)
        except subprocess.CalledProcessError as error:
            reason = first_line(error.stderr)
    found: dict[str, set[str] | str] = {}
    for tag in tags:
        if conventions.tag_commit(tag) is None:
            found[tag] = f"couldn't fetch {tag} from origin: {reason}"
            continue
        with worktree(f"refs/tags/{tag}") as tree:
            # Trusted: the repository's own configs, as released.
            env = {**os.environ, "MISE_TRUSTED_CONFIG_PATHS": str(tree)}
            command = ["mise", "tasks", "ls", "--all", "--json"]
            listed = subprocess.run(command, cwd=tree, env=env, capture_output=True, text=True)
        try:
            if listed.returncode:
                raise ValueError(first_line(listed.stderr))
            found[tag] = {task["name"] for task in json.loads(listed.stdout)}
        except (ValueError, TypeError, KeyError) as error:
            found[tag] = f"couldn't list {tag}'s tasks: {error}"
    return found


def release_tag(deployment: Deployment, tags: set[str]) -> str | None:
    """The tag in `tags` of the pinned version's release; None when there's none."""
    tag = deployment.version and conventions.tag(deployment.app, deployment.version)
    return tag if tag in tags else None


def deployed_app(deployment: Deployment, apps: Mapping[str, conventions.App]) -> conventions.App:
    """The Deployment's app; exits when the app is gone."""
    if deployment.app not in apps:
        sys.exit(f"{deployment.path}: {deployment.app} isn't an app")
    return apps[deployment.app]


def release_tags(found: Iterable[Deployment]) -> set[str]:
    """The local tags, plus the origin's for any pin they miss."""
    tags = set(conventions.run("git", "tag", "--list").split())
    pinned = [conventions.tag(d.app, d.version) for d in found if d.version is not None]
    missing = [f"refs/tags/{tag}" for tag in pinned if tag not in tags]
    if not missing or "origin" not in conventions.run("git", "remote").split():
        return tags
    refs = conventions.run("git", "ls-remote", "--tags", "--refs", "origin", *missing).split()
    return tags | {ref.removeprefix("refs/tags/") for ref in refs[1::2]}


# A secrets file's shape: a dict is a table, which may be left out, of only those
# keys, or any bare key with ANY; `str` a non-empty string; another string that
# value; and a (test, description) pair a value (None when left out) passing the test.
ANY = "*"
BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
RECIPIENTS = (
    lambda r: isinstance(r, list) and len(r) == 1 and str(r[0]).startswith("age1pq1"),
    "a list of exactly one post-quantum recipient (age1pq1…)",
)
OPTIONAL_STRING = (lambda v: v is None or isinstance(v, str), "a string")
PROFILE = {
    "providers": {ANY: {"type": "age", "recipients": RECIPIENTS}},
    "secrets": {ANY: {"provider": str, "value": str, "description": OPTIONAL_STRING}},
}
SECRETS_SHAPE = {"profiles": dict.fromkeys(PROFILES, PROFILE)}
# Upper snake case, and none of the names the tooling sets itself.
SECRET_NAME = re.compile(r"(?!PATH$|DEPLOY_|FNOX_)[A-Z][A-Z0-9_]*")


def shape_problems(value: Any, shape: Any, where: str = "") -> list[str]:
    """How `value` differs from `shape`, one line each, naming the dotted key."""
    if shape is str:
        ok, wanted = isinstance(value, str) and value != "", "a non-empty string"
    elif isinstance(shape, str):
        ok, wanted = value == shape, f'"{shape}"'
    elif not isinstance(shape, dict):
        ok, wanted = shape[0](value), shape[1]
    elif not isinstance(value, dict):
        ok, wanted = False, "a table"
    else:
        lines = []
        for key in [*value, *(k for k in shape if k not in value and k != ANY)]:
            item, at = shape.get(key, shape.get(ANY)), f"{where}.{key}" if where else key
            if item is None:
                lines.append(f"`{at}` isn't allowed: only {', '.join(shape)}")
            elif key not in shape and not BARE_KEY.fullmatch(key):
                lines.append(f"`{at}` needs a name of only letters, digits, _ and -")
            elif key in value or not isinstance(item, dict):
                lines += shape_problems(value.get(key), item, at)
        return lines
    return [] if ok else [f"`{where}` must be {wanted}"]


def secrets_file_problems(text: str, app: str, previews: bool) -> list[str]:
    """What's wrong with a secrets file: anything but age-encrypted secrets in its profiles."""
    try:
        config = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        return [f"{SECRETS_FILE} isn't valid TOML: {error}"]
    lines = shape_problems(config, SECRETS_SHAPE)
    for name, profile in ({} if lines else config.get("profiles", {})).items():
        if name == "preview" and not previews:
            lines.append(
                f"`profiles.preview`: {app} has no `preview` task, so no preview GitHub environment"
            )
        for secret, settings in profile.get("secrets", {}).items():
            where = f"profiles.{name}.secrets.{secret}"
            if not SECRET_NAME.fullmatch(secret):
                lines.append(
                    f"`{where}` needs an upper snake case name that isn't PATH and doesn't"
                    " start with DEPLOY_ or FNOX_"
                )
            if settings["provider"] not in profile.get("providers", {}):
                lines.append(f"`{where}.provider` must be a provider of its profile")
    return [f"{SECRETS_FILE}: {line}" for line in lines]


def read_secrets_file(path: Path) -> dict[str, Any]:
    """The secrets file at `path`, if any; exits when `check` would fail its shape."""
    try:
        config = tomllib.loads(read(path) or "")
    except tomllib.TOMLDecodeError:
        config = None
    if config is None or shape_problems(config, SECRETS_SHAPE):
        sys.exit(f"{path} isn't a valid secrets file; run `mise run //deploy:check`")
    return config


def problems(apps: Mapping[str, conventions.App]) -> list[str]:
    """What's wrong with environments/, one line each; empty when it's valid."""
    order = environments()["order"]
    found = deployments()
    lines = []
    tags: set[str] | None
    try:
        tags = release_tags(found)
    except subprocess.CalledProcessError as error:
        # Report this, not each pin: without the origin's tags, none can be checked.
        lines.append(f"couldn't read origin's tags: {first_line(error.stderr)}")
        tags = None
    pinned = [release_tag(d, tags) for d in found if d.app in apps and tags is not None]
    releases = released_tasks(tag for tag in pinned if tag is not None)
    for d in found:
        where = f"{d.path}: "
        if d.environment not in order:
            lines.append(f"{where}environment {d.environment} isn't in environments.toml's order")
            continue
        if d.app not in apps:
            lines.append(f"{where}{d.app} isn't an app")
            continue
        app = apps[d.app]
        if app.kind is None:
            lines.append(f"{where}{d.app} isn't deployable (it needs {DEPLOY_TASKS})")
            continue
        stack = f"Pulumi.{d.environment}.yaml"
        if app.kind == "pulumi" and not (d.path / stack).exists():
            lines.append(f"{where}{stack} is missing")
        if (text := read(d.path / SECRETS_FILE)) is not None:
            lines += [where + line for line in secrets_file_problems(text, d.app, app.previews)]
        if d.settings is None:
            lines.append(f"{where}deployment.toml is missing")
        if d.version is None or tags is None:
            continue
        tag = release_tag(d, tags)
        released = releases[tag] if tag else set()
        if tag is None:
            lines.append(
                f"{where}{d.app} {d.version} has no release tag"
                f" ({conventions.tag(d.app, d.version)})"
            )
        elif isinstance(released, str):
            lines.append(where + released)
        elif not app.with_tasks(released).deployable:
            lines.append(
                f"{where}{d.app} {d.version}'s release isn't deployable (it needs {DEPLOY_TASKS}):"
                " pin a newer release, or leave version out until one exists"
            )
    deployed = {d.app for d in found}
    needs = {"pulumi": "`preview` and `deploy` tasks", "pages": "a `pages` task"}
    for app in apps.values():
        if app.kind is not None and app.name not in deployed:
            lines.append(
                f"{app.root}: {app.name} has {needs[app.kind]} but no Deployment in {ENVIRONMENTS}/"
            )
    return lines


def check() -> None:
    lines = problems(conventions.apps())
    sys.stderr.write("".join(f"{line}\n" for line in lines))
    sys.exit(1 if lines else 0)


def github_environment(app: str, environment: str, profile: str) -> str:
    """The GitHub environment whose FNOX_AGE_KEY decrypts secrets `profile`:
    `<app>-<environment>` for deploys, with `-preview` for previews and drift checks."""
    return f"{app}-{environment}" + ("-preview" if profile == "preview" else "")


def stage_plan(app: conventions.App, environment: str, name: str) -> dict[str, Any]:
    """What stage `name` (preview, deploy or drift) of the app's Deployment
    runs: deployment.yaml reads its choices only from this."""
    pages, deploys = app.kind == "pages", name == "deploy"
    profile = "deploy" if deploys else "preview"
    return {
        "stage": name,
        # Without a preview task, an app has no preview environment: a Pages
        # site's build needs no secrets.
        "github_environment": (
            github_environment(app.name, environment, profile) if deploys or app.previews else ""
        ),
        # A Pages app previews and deploys by building its site.
        "task": "pages" if pages and name != "drift" else name,
        "secrets": profile,
        # A release with no `drift` task passes.
        "if_present": name == "drift",
        # The run job records a GitHub deployment; the pages job does for a Pages app.
        "is_deployment": deploys and not pages,
        "pages": deploys and pages,
        # The run job's smoke check; the pages job runs a Pages app's.
        "smoke": deploys and not pages,
        # The follow-up jobs.
        "comment": name == "preview",
        "promote": deploys,
        "report": name != "preview",
        # Closes the failure issues a pass fixes (see RESOLVES).
        "resolve": name in RESOLVES,
    }


def describe(
    deployment: Deployment, apps: Mapping[str, conventions.App], tags: set[str], name: str
) -> dict[str, Any]:
    """The Deployment's stage `name` as a workflow matrix entry, and
    deployment.yaml's one input."""
    app = deployed_app(deployment, apps)
    return {
        "app": deployment.app,
        "environment": deployment.environment,
        "version": deployment.version,
        "tag": release_tag(deployment, tags),
        "root": app.root,
        **stage_plan(app, deployment.environment, name),
    }


STAGES = ("preview", "deploy", "drift")


def emit_matrix(found: Iterable[Deployment], name: str) -> None:
    """Emit the Deployments' stage `name` as `deployments`, workflow matrix
    entries (see `describe`)."""
    if name not in STAGES:
        sys.exit(f"stage {name} isn't one of {', '.join(STAGES)}")
    found = list(found)
    apps, tags = conventions.apps(), release_tags(found)
    conventions.emit("deployments", [describe(d, apps, tags, name) for d in found])


def changed(stage: str, before: str, after: str) -> None:
    """Emit `stage` of each Deployment whose pin differs between two commits."""
    olds = [] if re.fullmatch("0+", before) else deployments(before)
    pins = {(d.app, d.environment): d.version for d in olds}
    emit_matrix(
        (
            d
            for d in deployments(after)
            if d.version is not None and pins.get((d.app, d.environment)) != d.version
        ),
        stage,
    )


def list_deployments(stage: str, task: str) -> None:
    """Emit `stage` of every pinned Deployment, or those whose app has `task`."""
    found = [d for d in deployments() if d.version is not None]
    if task:
        apps = conventions.apps()
        found = [d for d in found if d.app in apps and apps[d.app].has(task)]
    emit_matrix(found, stage)


def notes(app: str, root: str, pin: str | None, version: str, ref: str) -> str:
    """The changelog sections after `pin` up to `version`, newest first, capped."""
    parts: list[str] = []
    for heading, body in conventions.changelog_sections(
        read(Path(root) / "CHANGELOG.md", ref) or ""
    ):
        if pin is not None and conventions.heads_release(heading, app, pin):
            break
        if not parts and not conventions.heads_release(heading, app, version):
            continue
        part = f"## {heading}\n\n{body.strip()}\n"
        if parts and sum(len(p) + 1 for p in parts) + len(part) > NOTES_LIMIT:
            blob = f"{conventions.tag(app, version)}/{root}/CHANGELOG.md"
            url = f"https://github.com/{conventions.repository()}/blob/{blob}"
            parts.append(f"Older releases are in [{app}'s changelog]({url}).\n")
            break
        parts.append(part)
    if not parts:
        sys.exit(f"{app}'s changelog has no section for {version} after {pin}")
    return "\n".join(parts)


def with_version(path: Path, text: str, version: str) -> str:
    """deployment.toml's `text` with its top-level `version` set, nothing else
    changed. An unpinned file gets the line under its opening comment when a
    blank line, a table or the end follows it, otherwise at the top."""
    line = f'version = "{version}"'
    table = re.search(r"^[ \t]*\[", text, flags=re.M)
    end = len(text) if table is None else table.start()
    value = r"""^[ \t]*version[ \t]*=[ \t]*(?:"[^"\n]*"|'[^'\n]*')"""
    top, found = re.subn(value, line, text[:end], count=1, flags=re.M)
    # The opening comment: every line before the first that isn't a comment.
    comment = re.split(r"^(?![ \t]*#)", text, maxsplit=1, flags=re.M)[0]
    if found:
        text = top + text[end:]
    elif comment and re.match(r"[ \t]*(?:\n|\[|\Z)", text[len(comment) :]):
        text = comment.rstrip("\n") + f"\n{line}\n" + text[len(comment) :]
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


def propose(deployment: Deployment, version: str, base: str) -> dict[str, Any] | None:
    """Open or update the Deployment's Deploy pull request for `version`, from
    a worktree of `base`, so this checkout's working tree and index stay as
    they are; None when the pin is already `version` or newer."""
    app, environment, pinned = deployment.app, deployment.environment, deployment.version
    if pinned is not None and version_key(pinned) >= version_key(version):
        newer = "" if version_key(pinned) == version_key(version) else f", newer than {version}"
        print(f"{app} is already at {pinned} in {environment}{newer}", file=sys.stderr)
        return None
    title = f"chore(deploy): {app} v{version} to {environment}"
    body = notes(app, deployed_app(deployment, conventions.apps()).root, pinned, version, base)
    branch = f"deploy/{environment}/{app}"
    path = deployment.path / "deployment.toml"
    text = with_version(path, read(path, base) or "", version)
    no_identity = subprocess.run(["git", "config", "user.email"], capture_output=True).returncode
    identity = ("-c", f"user.name={BOT[0]}", "-c", f"user.email={BOT[1]}") if no_identity else ()
    with worktree(base) as tree:
        (tree / path).parent.mkdir(parents=True, exist_ok=True)
        (tree / path).write_text(text)
        git = ("git", "-C", str(tree))
        conventions.run(*git, "add", "--", str(path))
        conventions.run(*git, *identity, "commit", "-q", "--no-verify", "-m", title)
        push = ("push", "-q", "--no-verify", "--force", "origin", f"HEAD:refs/heads/{branch}")
        try:
            conventions.run(*git, *GH_CREDENTIALS, *push)
        except subprocess.CalledProcessError as error:
            sys.exit(f"couldn't push {branch} to origin: {error.stderr.strip()}")
    fields = "number,url,autoMergeRequest,isCrossRepository"
    listed = conventions.gh("pr", "list", "--head", branch, "--base", MAIN, "--json", fields)
    found = [pull for pull in json.loads(listed) if not pull["isCrossRepository"]]
    text_args = ("--title", title, "--body-file", "-")
    if found:
        pull = found[0]
        conventions.gh("pr", "edit", str(pull["number"]), *text_args, input=body)
    else:
        url = conventions.gh(
            "pr", "create", "--head", branch, "--base", MAIN, *text_args, input=body
        )
        pull = {"number": int(url.strip().rsplit("/", 1)[1]), "url": url.strip()}
    if auto_merge(deployment, environments(base)):
        conventions.gh("pr", "merge", str(pull["number"]), "--auto", "--squash")
    elif pull.get("autoMergeRequest"):
        conventions.gh("pr", "merge", str(pull["number"]), "--disable-auto")
    return {"number": pull["number"], "url": pull["url"]}


def chain(app: str) -> tuple[str, list[Deployment]]:
    """The origin's main, fetched, and the app's Deployments there, in order."""
    conventions.run("git", "fetch", "-q", "origin", MAIN)
    base = conventions.run("git", "rev-parse", "FETCH_HEAD").strip()
    found = {d.environment: d for d in deployments(base) if d.app == app}
    return base, [found[e] for e in environments(base)["order"] if e in found]


def open_pull_request(tag: str) -> None:
    """Propose the release `tag`, `<app>-v<version>`, to the first environment
    in the app's Chain; emit it."""
    release = re.fullmatch(r"(.+)-v(\d+\.\d+\.\d+.*)", tag)
    if release is None:
        sys.exit(f"{tag} isn't a release tag, <app>-v<version>")
    app, version = release.groups()
    base, found = chain(app)
    if not found:
        print(f"{app} has no Deployment: nothing to open", file=sys.stderr)
        conventions.emit("pull_request", None)
        return
    conventions.emit("pull_request", propose(found[0], version, base))


def promote(app: str, environment: str, version: str) -> None:
    """Propose `version`, deployed to `environment`, to the next one; emit it."""
    base, found = chain(app)
    names = [d.environment for d in found]
    if environment not in names:
        sys.exit(f"{app} has no Deployment in {environment}")
    index = names.index(environment)
    pinned = found[index].version
    if index + 1 == len(found):
        why = f"{environment} ends {app}'s Chain: nothing to promote"
    elif pinned is None:
        why = f"{app} has no release pinned in {environment} now, not {version}: not promoting it"
    elif pinned != version:
        why = f"{app} is now at {pinned} in {environment}, not {version}: not promoting it"
    else:
        conventions.emit("pull_request", propose(found[index + 1], version, base))
        return
    print(why, file=sys.stderr)
    conventions.emit("pull_request", None)


def checkout(tag: str, directory: str) -> None:
    """Fetch release `tag` and add a detached worktree of it at `directory`."""
    try:
        fetch_tags([tag])
    except subprocess.CalledProcessError as error:
        sys.exit(f"couldn't fetch {tag} from origin: {error.stderr.strip()}")
    conventions.run("git", "worktree", "add", "-q", "--detach", directory, f"refs/tags/{tag}")


def task_command(root: str, task: str) -> list[str]:
    return ["mise", "run", f"//{root}:{task}"]


def write_log(log: Path, output: str, code: int) -> None:
    """`run --log`'s directory: the output, and how the task ended."""
    log.mkdir(parents=True, exist_ok=True)
    (log / "output.log").write_text(output)
    (log / "outcome").write_text(("success" if code == 0 else "failure") + "\n")


# Not the key, a Python path set for the tooling (or by the caller), or
# mise's arguments for `run`.
NOT_FOR_TASKS = re.compile(r"FNOX_AGE_KEY$|PYTHONPATH$|usage_")


def run_task(
    app: str,
    environment: str,
    task: str,
    checkout: str = "",
    secrets: str = "",
    log: str = "",
    if_present: str = "false",
) -> None:
    """Run the app's task for the environment (see //deploy:run), with DEPLOY_* variables
    and, with `secrets`, that profile's secrets, redacted by fnox; exit as it does."""
    deployment_dir = (ENVIRONMENTS / environment / app).resolve()
    logs = Path(log).resolve() if log else None
    where = Path(checkout or ".").resolve()
    os.chdir(where)
    place = f" in {where}" if checkout else ""

    def fail(message: str) -> None:
        if logs is not None:
            write_log(logs, message + "\n", 1)
        sys.exit(message)

    apps = conventions.apps()
    if app not in apps:
        fail(f"{app} isn't an app{place}")
    if not apps[app].has(task):
        if if_present == "true":
            print(f"{app} has no {task} task{place}: nothing to run", file=sys.stderr)
            sys.exit(0)
        if checkout:
            fail(f"{app} has no {task} task{place}: is its release too old to deploy?")
    env = {k: v for k, v in os.environ.items() if not NOT_FOR_TASKS.match(k)} | {
        "DEPLOY_ENVIRONMENT": environment,
        "DEPLOY_GITHUB_ENVIRONMENT": github_environment(app, environment, "deploy"),
        "DEPLOY_PREVIEW_GITHUB_ENVIRONMENT": github_environment(app, environment, "preview"),
        "DEPLOY_DEPLOYMENT_DIR": str(deployment_dir),
    }
    command = task_command(apps[app].root, task)
    path = deployment_dir / SECRETS_FILE
    try:
        profiles = read_secrets_file(path).get("profiles", {}) if secrets else {}
    except SystemExit as error:
        fail(str(error.code))  # In the log too, so a preview's comment says why.
    if profiles.get(secrets, {}).get("secrets"):
        key = os.environ.get("FNOX_AGE_KEY", "")
        if not key.strip():
            name = github_environment(app, environment, secrets)
            setup = f"mise run //deploy:setup -- {environment} {app}"
            fail(f"{name} has no FNOX_AGE_KEY; run `{setup}`")
        # Only this file's secrets (no global config), failing rather than running without one.
        fnox = ("fnox", "-c", str(path), "-P", secrets, "--if-missing", "error", "--no-color")
        fnox += ("--non-interactive", "--no-daemon", "exec", "--redact", "--")
        # FNOX_CONFIG_DIR is for this fnox only, not any the task runs.
        command = [*fnox, "env", "-u", "FNOX_CONFIG_DIR", *command]
        env |= {"FNOX_AGE_KEY": key, "FNOX_CONFIG_DIR": os.devnull}
    # Always piped, as fnox redacts only output that isn't a terminal.
    lines = []
    with subprocess.Popen(
        command, env=env, stdout=PIPE, stderr=STDOUT, text=True, errors="replace"
    ) as process:
        for line in process.stdout or []:
            print(line, end="", flush=True)
            lines.append(line)
    if logs is not None:
        write_log(logs, "".join(lines), process.returncode)
    sys.exit(process.returncode)


# GitHub allows 65,536 characters per comment; leave room for the rest.
MAX_LOG = 60_000
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def run_url() -> str:
    """This workflow run's page, from the variables Actions sets."""
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    return f"{server}/{conventions.repository()}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"


def comment(app: str, environment: str, pull_request: str, log: str) -> None:
    """Post or update the Deployment's preview comment on the pull request; emit it."""
    if not pull_request.isdigit():
        sys.exit(f"usage: comment's <pull-request> is a number, not {pull_request!r}")
    repo = conventions.repository()
    marker = f"<!-- deploy preview: {app}/{environment} -->"
    outcome, output = Path(log, "outcome"), Path(log, "output.log")
    text = ANSI.sub("", output.read_text(errors="replace") if output.is_file() else "")
    if len(text) > MAX_LOG:
        text = "[... the start is cut: see the run for the whole output]\n" + text[-MAX_LOG:]
    fence = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", text)), default=0))
    body = (
        f"{marker}\n### Preview of {app} in {environment}:"
        f" {outcome.read_text().strip() if outcome.is_file() else 'failure'}\n\n"
        f"<details><summary>Output</summary>\n\n{fence}text\n{text.rstrip()}\n{fence}\n\n"
        f"</details>\n\n[The run]({run_url()})\n"
    )
    # By its marker: a pull request can change several Deployments.
    path = f"repos/{repo}/issues/{pull_request}/comments"
    pages = json.loads(conventions.gh("api", "--paginate", "--slurp", path))
    mine = next((c for page in pages for c in page if c["body"].startswith(marker)), None)
    url = path if mine is None else f"repos/{repo}/issues/comments/{mine['id']}"
    args = ("--method", "POST" if mine is None else "PATCH", url)
    posted = json.loads(
        conventions.gh("api", *args, "--input", "-", input=json.dumps({"body": body}))
    )
    conventions.emit("comment", {"id": posted["id"], "url": posted["html_url"]})


# Each stage that can fail: its issue's title, and the text of the issue or comment.
ISSUES = {
    "deploy": (
        "Deploy failed: {app} v{version} to {environment}",
        "Deploying {app} v{version} to {environment} failed: {run}.",
    ),
    "smoke": (
        "Smoke check failed: {app} v{version} in {environment}",
        "{app} v{version} deployed to {environment}, but its smoke check failed: {run}.",
    ),
    "promote": (
        "Promote failed: {app} v{version} from {environment}",
        "{app} v{version} deployed to {environment}, but opening its Deploy pull request"
        " for the next environment failed: {run}.",
    ),
    "drift": (
        "Drift check failed: {app} in {environment}",
        "{app}'s live state in {environment} (v{version}) differs from its stack,"
        " or the check couldn't run: {run}.",
    ),
}


def open_issues() -> list[dict[str, Any]]:
    """Every open issue's number, title and URL. Listed rather than searched:
    search is indexed with a lag, so a second failure soon after the first
    would miss its issue and open another."""
    fields = ("--state", "open", "--limit", "1000", "--json", "number,title,url")
    return json.loads(conventions.gh("issue", "list", *fields))


def issue(stage: str, app: str, environment: str, version: str) -> None:
    """Open an issue about the Deployment's failed `stage`, or comment on it; emit it."""
    run = f"see [the run]({run_url()})"
    values = {"app": app, "environment": environment, "version": version, "run": run}
    title, text = (template.format(**values) for template in ISSUES[stage])
    same = next((i for i in open_issues() if i["title"] == title), None)
    if same is None:
        url = conventions.gh("issue", "create", "--title", title, "--body-file", "-", input=text)
        same = {"number": int(url.strip().rsplit("/", 1)[1]), "url": url.strip()}
    else:
        conventions.gh("issue", "comment", str(same["number"]), "--body-file", "-", input=text)
    conventions.emit("issue", {"number": same["number"], "url": same["url"]})


# Each stage that passing closes issues for, and the failed stages it fixes:
# a deploy that passes has deployed, smoke-checked and promoted.
RESOLVES = {"deploy": ("deploy", "smoke", "promote"), "drift": ("drift",)}


def failure_title(stage: str, app: str, environment: str) -> re.Pattern[str]:
    """The titles of the Deployment's `stage` failure issues, for any version."""
    template = ISSUES[stage][0]
    parts = (part.format(app=app, environment=environment) for part in template.split("{version}"))
    return re.compile(r"\S+".join(re.escape(part) for part in parts))


def resolve(stage: str, app: str, environment: str) -> None:
    """Close the Deployment's open failure issues that `stage` passing fixes,
    each with a comment linking this run; emit their numbers."""
    titles = [failure_title(failed, app, environment) for failed in RESOLVES[stage]]
    found = [i for i in open_issues() if any(title.fullmatch(i["title"]) for title in titles)]
    what = {"deploy": "deploy to", "drift": "drift check in"}[stage]
    text = f"{app}'s {what} {environment} passed: see [the run]({run_url()})."
    for i in found:
        conventions.gh("issue", "close", str(i["number"]), "--comment", text)
    conventions.emit("resolved", [i["number"] for i in found])


COMMANDS = {
    "check": check,
    "changed": changed,
    "list": list_deployments,
    "open": open_pull_request,
    "promote": promote,
    "checkout": checkout,
    "run": run_task,
    "comment": comment,
    "issue": issue,
    "resolve": resolve,
}


def main() -> None:
    command, *args = sys.argv[1:] or [""]
    function = COMMANDS.get(command)
    if function is None or len(args) != function.__code__.co_argcount:
        sys.exit(f"usage: deploy.py {'|'.join(COMMANDS)} [args]: see the //deploy:* tasks")
    os.chdir(conventions.run("git", "rev-parse", "--show-toplevel").strip())
    if command in ("open", "promote", "comment", "issue", "resolve"):
        # gh's own choice can differ, such as a fork's `upstream`.
        os.environ["GH_REPO"] = conventions.repository()
    function(*args)


if __name__ == "__main__":
    main()
