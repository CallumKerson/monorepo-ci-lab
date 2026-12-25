"""Write an app group's version into every component's manifest and lockfile
entry, so the components can't drift from the app (docs/adr/0023):

    cd apps/<app> && python3 version_components.py <version>

The `release-components` task template in .config/mise.toml runs it before the
app's `prepare-release` task, whose stdout is the release notes, so it prints
nothing.
"""

import re
import subprocess
import sys
from pathlib import Path

# Manifests with a version field, and the lockfile at the repository root that
# records each package's version too.
LOCKFILES = {"pyproject.toml": "uv.lock", "Cargo.toml": "Cargo.lock", "package.json": None}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE, text=True).stdout


def field(path: Path, text: str, key: str) -> re.Match[str]:
    """`key`'s string value in the manifest's own table ([project] or [package])."""
    if path.name == "package.json":
        match = re.search(rf'^  "{key}": "([^"]*)"', text, re.MULTILINE)
    else:
        name = "project" if path.name == "pyproject.toml" else "package"
        table = re.search(rf"^\[{name}\]\n(.*?)(?=^\[|\Z)", text, re.MULTILINE | re.DOTALL)
        pattern = re.compile(rf'^{key} = "([^"]*)"', re.MULTILINE)
        match = pattern.search(text, table.start(1), table.end(1)) if table else None
    if match is None:
        sys.exit(f"{path} needs its own {key} field (not {key}.workspace)")
    return match


def write_version(path: Path, version: str, root: Path) -> None:
    text = path.read_text()
    match = field(path, text, "version")
    lockfile = LOCKFILES[path.name]
    if lockfile and (root / lockfile).exists():
        name = re.escape(field(path, text, "name").group(1))
        entry = rf'(\[\[package\]\]\nname = "{name}"\nversion = ")[^"]*"'
        locked, found = re.subn(entry, rf'\g<1>{version}"', (root / lockfile).read_text())
        if found != 1:
            sys.exit(f"{lockfile} needs one entry for {path}, not {found}")
        (root / lockfile).write_text(locked)
    path.write_text(text[: match.start(1)] + version + text[match.end(1) :])


def main() -> None:
    [version] = sys.argv[1:]
    root = Path(git("rev-parse", "--show-toplevel").strip())
    for file in git("ls-files").splitlines():
        if Path(file).name in LOCKFILES:
            write_version(Path(file), version, root)


if __name__ == "__main__":
    main()
