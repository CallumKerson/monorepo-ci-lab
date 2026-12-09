"""Deploy the monorepo's apps through environments, one Deploy pull request each.

Environments are data in environments/. environments.toml lists them in
`order`, with each one's defaults in a table of its own. Each Deployment, an
app in an environment, is a directory environments/<environment>/<app>/ with
a deployment.toml pinning the app's released `version`, and, for an app that
deploys with Pulumi, its stack config, Pulumi.<environment>.yaml. An app's
Chain is the environments in `order` where it has a Deployment.

A Deployment whose tasks need secrets also has a secrets file, fnox.toml,
holding them age-encrypted in two fnox profiles: `deploy`, for the GitHub
environment <app>-<environment>, and `preview`, for
<app>-<environment>-preview. Each profile has one age provider, whose one
post-quantum recipient is the public half of that GitHub environment's
FNOX_AGE_KEY. Nothing else may be in it.

Apps are found as the release tooling finds them (release.py): every
top-level directory in apps/. An app is deployable when it has `preview` and
`deploy` tasks (it deploys with Pulumi), or a `pages` task (GitHub Pages).
The tooling knows no app: only these conventions.
"""

import argparse
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import release

ENVIRONMENTS = Path("environments")
ORDER_FILE = ENVIRONMENTS / "environments.toml"
SECRETS_FILE = "fnox.toml"
# The secrets file's profiles: one per GitHub environment of a Deployment.
PROFILES = ("deploy", "preview")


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
    """Every directory environments/<environment>/<app>/, in path order.

    From the working tree, or from the commit `ref` names.
    """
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
    """Whether the Deployment's pull requests merge themselves: its own
    `auto_merge`, else its environment's default from `config`
    (environments.toml)."""
    defaults = config.get(deployment.environment, {})
    return bool({**defaults, **(deployment.settings or {})}.get("auto_merge", False))


def kind(root: str, tasks: set[str]) -> str | None:
    """How the app at `root` deploys: "pages", "pulumi", or None when it isn't deployable."""
    if f"//{root}:pages" in tasks:
        return "pages"
    if {f"//{root}:preview", f"//{root}:deploy"} <= tasks:
        return "pulumi"
    return None


def candidate_tags(deployment: Deployment) -> list[str]:
    """The tags the pinned version's release may have, current form first."""
    if deployment.version is None:
        return []
    return [
        release.tag(deployment.app, deployment.version),
        release.legacy_tag(deployment.app, deployment.version),
    ]


def release_tag(deployment: Deployment, tags: set[str]) -> str | None:
    """The tag in `tags` of the pinned version's release; None when there's none."""
    return next((tag for tag in candidate_tags(deployment) if tag in tags), None)


def describe(
    deployment: Deployment, apps: Mapping[str, str], tasks: set[str], tags: set[str]
) -> dict[str, str | None]:
    """The Deployment as a workflow matrix entry: app, environment, version,
    tag and kind ("pulumi" or "pages")."""
    return {
        "app": deployment.app,
        "environment": deployment.environment,
        "version": deployment.version,
        "tag": release_tag(deployment, tags),
        "kind": kind(apps[deployment.app], tasks),
    }


def release_tags(found: Iterable[Deployment]) -> set[str]:
    """The local tags, plus the origin's for any pin they miss.

    CI's test jobs check out no tags, and a fork's clone may lack upstream's.
    Raises CalledProcessError when the origin can't be read.
    """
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
    """What's wrong with a Deployment's secrets file, `text`: anything but
    age-encrypted secrets in profiles `deploy` and `preview` (only when the
    app `previews`, so has a preview GitHub environment)."""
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
            if key not in ("providers", "secrets")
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
        secrets = profile.get("secrets", {})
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
        # Without the origin's tags, a missing one can't be told apart from
        # one only the origin has, so report this instead of each pin.
        reason = next(iter(error.stderr.strip().splitlines()), "")
        lines.append(f"couldn't read origin's tags: {reason}")
        tags = None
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
        elif d.version is None:
            lines.append(f"{where}deployment.toml has no version")
        elif tags is not None and release_tag(d, tags) is None:
            lines.append(
                f"{where}{d.app} {d.version} has no release tag ({release.tag(d.app, d.version)})"
            )
    # Pages apps don't need a Deployment yet: the release workflow still
    # deploys them directly until #238 moves them onto the deploy flow.
    deployed = {d.app for d in found}
    for app, root in apps.items():
        if kind(root, tasks) == "pulumi" and app not in deployed:
            lines.append(
                f"{root}: {app} has `preview` and `deploy` tasks but no Deployment"
                f" in {ENVIRONMENTS}/"
            )
    return lines


def check() -> None:
    lines = problems(release.find_apps(), release.task_names())
    for line in lines:
        print(line, file=sys.stderr)
    sys.exit(1 if lines else 0)


def parser() -> argparse.ArgumentParser:
    """The command line: one subcommand each, whose `run` takes the parsed arguments."""
    cli = argparse.ArgumentParser(
        prog="deploy.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = cli.add_subparsers(metavar="command", required=True)
    commands.add_parser(
        "check", help="fail, naming each problem, if environments/ isn't valid"
    ).set_defaults(run=lambda args: check())
    return cli


def main() -> None:
    args = parser().parse_args()
    os.chdir(release.run("git", "rev-parse", "--show-toplevel").strip())
    args.run(args)


if __name__ == "__main__":
    main()
