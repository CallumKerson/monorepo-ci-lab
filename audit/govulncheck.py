# /// script
# requires-python = ">=3.14"
# ///
"""Run govulncheck on every module in go.work and write one SARIF file.

govulncheck checks one module at a time and writes paths relative to it
(`go.mod`, `main.go`), so a workspace needs one run per module. Code scanning
takes one run per tool and category in an upload, and resolves paths from the
repository root. So this script prefixes each path with its module's
directory and merges the runs into one.

Exits 1 when govulncheck reports anything, like the other auditors.

Usage: uv run --no-project govulncheck.py OUTPUT (from the repository root)
"""

import json
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path


def modules(go_work: dict) -> list[str]:
    """Module directories from `go work edit -json`, without the leading ./."""
    return [use["DiskPath"].removeprefix("./") for use in go_work.get("Use", [])]


def prefix_paths(node: object, directory: str) -> None:
    """Make every module-relative path in a SARIF document repository-relative.

    govulncheck marks them with the `%SRCROOT%` base, the module's directory.
    """
    if isinstance(node, dict):
        if node.get("uriBaseId") == "%SRCROOT%" and "uri" in node:
            node["uri"] = f"{directory}/{node['uri']}"
            del node["uriBaseId"]
        for value in node.values():
            prefix_paths(value, directory)
    elif isinstance(node, list):
        for value in node:
            prefix_paths(value, directory)


def merge(documents: Iterable[dict]) -> dict:
    """One SARIF document with one run: every result, and each rule once."""
    documents = list(documents)
    runs = [run for document in documents for run in document["runs"]]
    rules = {rule["id"]: rule for run in runs for rule in run["tool"]["driver"].get("rules", [])}
    driver = {**runs[0]["tool"]["driver"], "rules": sorted(rules.values(), key=lambda r: r["id"])}
    return {
        **{k: v for k, v in documents[0].items() if k != "runs"},
        "runs": [
            {"tool": {"driver": driver}, "results": [r for run in runs for r in run["results"]]}
        ],
    }


def run(*argv: str) -> str:
    result = subprocess.run(argv, capture_output=True, text=True)
    if result.returncode != 0:
        sys.stderr.write(result.stdout + result.stderr)
        raise SystemExit(f"{' '.join(argv)} failed")
    return result.stdout


def main(argv: list[str]) -> int:
    (output,) = argv
    documents = []
    for directory in modules(json.loads(run("go", "work", "edit", "-json"))):
        document = json.loads(run("govulncheck", "-C", directory, "-format", "sarif", "./..."))
        prefix_paths(document, directory)
        documents.append(document)
    merged = merge(documents)
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(json.dumps(merged, indent=2) + "\n")
    found = len(merged["runs"][0]["results"])
    print(f"govulncheck: {found} findings in {len(documents)} modules", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
