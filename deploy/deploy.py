"""Deploy the monorepo's apps through environments, one Deploy pull request each.

    deploy.py check    fail, naming each problem, if environments/ isn't valid

Environments are data in environments/. environments.toml lists them in
`order`, with each one's defaults in a table of its own. Each Deployment, an
app in an environment, is a directory environments/<environment>/<app>/ with
a deployment.toml pinning the app's released `version`, and, for an app that
deploys with Pulumi, its stack config, Pulumi.<environment>.yaml. An app's
Chain is the environments in `order` where it has a Deployment.

Apps are found as the release tooling finds them (release.py): every
top-level directory in apps/. An app is deployable when it has `preview` and
`deploy` tasks (it deploys with Pulumi), or a `pages` task (GitHub Pages).
The tooling knows no app: only these conventions.
"""

import os
import sys
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import release

ENVIRONMENTS = Path("environments")
ORDER_FILE = ENVIRONMENTS / "environments.toml"


@dataclass(frozen=True)
class Deployment:
    app: str
    environment: str
    version: str | None

    @property
    def path(self) -> Path:
        return ENVIRONMENTS / self.environment / self.app


def environment_order() -> list[str]:
    return tomllib.loads(ORDER_FILE.read_text())["order"]


def deployments() -> list[Deployment]:
    """Every directory environments/<environment>/<app>/, in path order."""
    found = []
    for path in sorted(ENVIRONMENTS.glob("*/*/")):
        file = path / "deployment.toml"
        settings = tomllib.loads(file.read_text()) if file.exists() else {}
        found.append(Deployment(path.name, path.parent.name, settings.get("version")))
    return found


def kind(app: str, root: str, tasks: set[str]) -> str | None:
    """How the app deploys: "pages", "pulumi", or None when it isn't deployable."""
    if f"//{root}:pages" in tasks:
        return "pages"
    if {f"//{root}:preview", f"//{root}:deploy"} <= tasks:
        return "pulumi"
    return None


def release_tags() -> set[str]:
    """Local tags and the origin's: CI's test jobs check out no tags."""
    tags = set(release.run("git", "tag", "--list").split())
    if "origin" in release.run("git", "remote").split():
        refs = release.run("git", "ls-remote", "--tags", "--refs", "origin").split()
        tags |= {ref.removeprefix("refs/tags/") for ref in refs[1::2]}
    return tags


def problems(apps: Mapping[str, str], tasks: set[str]) -> list[str]:
    """What's wrong with environments/, one line each; empty when it's valid."""
    order = environment_order()
    found = deployments()
    tags = release_tags() if found else set()
    lines = []
    for d in found:
        where = f"{d.path}: "
        if d.environment not in order:
            lines.append(f"{where}environment {d.environment} isn't in environments.toml's order")
            continue
        if d.app not in apps:
            lines.append(f"{where}{d.app} isn't an app")
            continue
        how = kind(d.app, apps[d.app], tasks)
        if how is None:
            lines.append(
                f"{where}{d.app} isn't deployable"
                " (it needs `preview` and `deploy` tasks, or a `pages` task)"
            )
            continue
        stack = f"Pulumi.{d.environment}.yaml"
        if how == "pulumi" and not (d.path / stack).exists():
            lines.append(f"{where}{stack} is missing")
        if d.version is None:
            lines.append(f"{where}deployment.toml has no version")
        elif not {release.tag(d.app, d.version), release.legacy_tag(d.app, d.version)} & tags:
            lines.append(
                f"{where}{d.app} {d.version} has no release tag ({release.tag(d.app, d.version)})"
            )
    # Pages apps don't need a Deployment yet: the release workflow still
    # deploys them directly until they move onto the deploy flow.
    deployed = {d.app for d in found}
    for app, root in apps.items():
        if kind(app, root, tasks) == "pulumi" and app not in deployed:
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


# Each command and the number of arguments it takes.
COMMANDS: dict[str, tuple[Callable[..., None], int]] = {
    "check": (check, 0),
}


def main() -> None:
    os.chdir(release.run("git", "rev-parse", "--show-toplevel").strip())
    command, *args = sys.argv[1:] or [""]
    if command not in COMMANDS or len(args) != COMMANDS[command][1]:
        sys.exit(__doc__)
    COMMANDS[command][0](*args)


if __name__ == "__main__":
    main()
