# /// script
# requires-python = ">=3.14"
# ///
"""Run an auditor and write its SARIF report, whether or not it finds anything.

The auditors exit 1 when they find something, but mise caches only tasks that
succeed, and pull requests reuse main's cached report while the files an audit
reads are unchanged. So this exits 0 for any valid report and prints the
number of findings. It fails only when the auditor does: another exit status,
or output that is not a SARIF document.

It also makes file:// paths relative to the repository root.

Usage: uv run --no-project sarif.py OUTPUT -- COMMAND [ARG ...]
(from the repository root)
"""

import json
import subprocess
import sys
from pathlib import Path

FINDINGS = 1  # the auditor exits 1 when it finds something


def findings(document: object) -> int:
    """The number of results in a SARIF document; ValueError if it is not one."""
    if not isinstance(document, dict) or not isinstance(document.get("runs"), list):
        raise ValueError("not a SARIF document: no runs")
    return sum(len(run.get("results", [])) for run in document["runs"])


def relative(uri: str, root: Path) -> str:
    """A file:// URI under ROOT as a path relative to it; others unchanged."""
    if not uri.startswith("file://"):
        return uri
    path = Path(uri.removeprefix("file://"))
    return str(path.relative_to(root)) if path.is_relative_to(root) else uri


def relativise(document: dict, root: Path) -> None:
    """Make every file:// path in DOCUMENT relative to ROOT."""
    for run in document["runs"]:
        for result in run.get("results", []):
            for location in result.get("locations", []):
                artifact = location.get("physicalLocation", {}).get("artifactLocation", {})
                if "uri" in artifact:
                    artifact["uri"] = relative(artifact["uri"], root)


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
    relativise(document, Path.cwd().resolve())
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(json.dumps(document, indent=2) + "\n")
    print(f"{command[0]}: {found} findings, written to {output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
