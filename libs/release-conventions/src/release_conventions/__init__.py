"""The repository's conventions that the release and deploy tooling share
(docs/adr/0039): what an app is, how its releases are named, and how the
tools call git, GitHub and the workflow they run in.

Every top-level directory in apps/ is an app (docs/adr/0023). A release is
tagged `<name>-v<version>`, made through a release pull request on branch
`release/<name>` titled `chore(release): <name> v<version>`, and has a
changelog section headed `<name> [v<version>](<release URL>)`.
"""

import json
import os
import re
import subprocess
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

APPS = "apps"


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


# --- Apps ---------------------------------------------------------------------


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


def task_names() -> set[str]:
    return {task["name"] for task in json.loads(run("mise", "tasks", "ls", "--all", "--json"))}


def apps() -> dict[str, App]:
    """App name to App, with the tasks mise lists."""
    tasks = frozenset(task_names())
    return {name: App(name, root, tasks) for name, root in find_apps().items()}


# --- Releases -----------------------------------------------------------------


def tag(name: str, version: str) -> str:
    return f"{name}-v{version}"


def tag_pattern(name: str) -> str:
    """A regular expression that matches the app's release tags."""
    return f"^{re.escape(tag(name, ''))}[0-9]"


def tag_version(name: str, tag_name: str) -> str | None:
    """The version that `tag_name` releases, or None when it isn't the app's tag."""
    prefix = tag(name, "")
    return tag_name.removeprefix(prefix) if re.match(tag_pattern(name), tag_name) else None


def tag_commit(tag_name: str) -> str | None:
    """The commit the tag points at, if the tag exists."""
    try:
        return run("git", "rev-parse", "-q", "--verify", f"refs/tags/{tag_name}^{{commit}}").strip()
    except subprocess.CalledProcessError:
        return None


def release_url(name: str, version: str) -> str:
    return f"https://github.com/{repository()}/releases/tag/{tag(name, version)}"


def release_branch(name: str) -> str:
    """The branch of the app's release pull request."""
    return f"release/{name}"


def release_title(name: str, version: str) -> str:
    """The title of the release pull request for `version`, and of its commit."""
    return f"chore(release): {name} v{version}"


def changelog_heading(name: str, version: str) -> str:
    """The heading of `version`'s section in the app's changelog."""
    return f"{_heading_start(name, version)}({release_url(name, version)})"


def _heading_start(name: str, version: str) -> str:
    # The heading without its link, which changes if the repository moves.
    return f"{name} [v{version}]"


def changelog_sections(changelog: str) -> list[tuple[str, str]]:
    """Each `## ` section of a changelog, newest first: its heading and body."""
    sections = re.split(r"^## ", changelog, flags=re.MULTILINE)[1:]
    return [(heading, body) for heading, _, body in (s.partition("\n") for s in sections)]


def heads_release(heading: str, name: str, version: str) -> bool:
    """Whether a changelog section with this heading is `version`'s: `[<tag>](<url>)`,
    from the release tasks in .config/mise.toml, or an older `<app> [v<version>]`."""
    return heading.startswith((f"[{tag(name, version)}]", _heading_start(name, version)))
