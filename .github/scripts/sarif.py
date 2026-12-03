# /// script
# requires-python = ">=3.14"
# ///
"""Run an auditor and write its SARIF report, whether or not it finds anything.

The auditors exit 1 when they find something, but mise caches only tasks that
succeed, and pull requests reuse main's cached report while the files an audit
reads are unchanged. So this exits 0 for any valid report and prints the
number of findings. It fails only when the auditor does: another exit status,
or output that is not a SARIF document.

It also points each dependency finding at its line. osv-scanner reports a
vulnerable package against its lockfile with no line, which code scanning
shows at line 1, so it never comments on a pull request's diff. This finds
the line that pins the package's version, which is the line a pull request
changes when it brings the vulnerable version in, and makes paths relative
to the repository root.

Usage: uv run --no-project sarif.py OUTPUT -- COMMAND [ARG ...]
(from the repository root)
"""

import json
import re
import subprocess
import sys
from pathlib import Path

FINDINGS = 1  # every auditor here exits 1 when it finds something

# osv-scanner's message: Package 'lodash@4.17.20' is vulnerable to ...
PACKAGE = re.compile(r"^Package '(?P<name>.+)@(?P<version>[^@']+)'")

# The line that pins a package's version in each lockfile, by file name.
VERSION_LINES = {
    # lodash@4.17.20: or '@types/node@26.6.11': (a peer suffix may follow)
    "pnpm-lock.yaml": r"^\s+'?{name}@{version}(?=['(:])",
    # name = "requests" then version = "2.25.0": the version line
    "uv.lock": r'^name = "{name}"\nversion = "{version}"$',
    "Cargo.lock": r'^name = "{name}"\nversion = "{version}"$',
    # require golang.org/x/text v0.3.0, alone or in a require block
    "go.mod": r"^(?:require\s+|\s+){name} v{version}(?=\s|$)",
}


def findings(document: object) -> int:
    """The number of results in a SARIF document; ValueError if it is not one."""
    if not isinstance(document, dict) or not isinstance(document.get("runs"), list):
        raise ValueError("not a SARIF document: no runs")
    return sum(len(run.get("results", [])) for run in document["runs"])


def version_line(path: str, text: str, name: str, version: str) -> int | None:
    """The 1-based line of TEXT (the lockfile at PATH) that pins NAME@VERSION."""
    pattern = VERSION_LINES.get(Path(path).name)
    if pattern is None:
        return None
    found = re.search(pattern.format(name=re.escape(name), version=re.escape(version)), text, re.M)
    return text.count("\n", 0, found.end()) + 1 if found else None


def relative(uri: str, root: Path) -> str:
    """A file:// URI under ROOT as a path relative to it; others unchanged."""
    if not uri.startswith("file://"):
        return uri
    path = Path(uri.removeprefix("file://"))
    return str(path.relative_to(root)) if path.is_relative_to(root) else uri


def locate(document: dict, root: Path) -> None:
    """Make paths relative to ROOT, and give each package finding its line."""
    texts: dict[str, str | None] = {}
    for run in document["runs"]:
        for result in run.get("results", []):
            package = PACKAGE.match(result.get("message", {}).get("text", ""))
            for location in result.get("locations", []):
                physical = location.get("physicalLocation", {})
                artifact = physical.get("artifactLocation", {})
                if "uri" not in artifact:
                    continue
                artifact["uri"] = path = relative(artifact["uri"], root)
                if package is None or "region" in physical:
                    continue
                if path not in texts:
                    file = root / path
                    texts[path] = file.read_text() if file.is_file() else None
                text = texts[path]
                line = text and version_line(path, text, package["name"], package["version"])
                if line:
                    physical["region"] = {"startLine": line}


def main(argv: list[str]) -> int:
    output, separator, *command = argv
    if separator != "--" or not command:
        raise SystemExit("Usage: sarif.py OUTPUT -- COMMAND [ARG ...]")
    # stderr passes through, so the auditor's own errors show in the log.
    result = subprocess.run(command, stdout=subprocess.PIPE, text=True)
    if result.returncode not in (0, FINDINGS):
        raise SystemExit(f"{command[0]} failed (exit status {result.returncode})")
    try:
        document = json.loads(result.stdout)
        found = findings(document)
    except ValueError as error:
        raise SystemExit(f"{command[0]}: {error}") from error
    locate(document, Path.cwd().resolve())
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(json.dumps(document, indent=2) + "\n")
    print(f"{command[0]}: {found} findings, written to {output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
