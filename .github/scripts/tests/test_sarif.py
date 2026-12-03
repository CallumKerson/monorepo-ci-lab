import json
import sys
from pathlib import Path

import pytest
import sarif

REPORT = {"version": "2.1.0", "runs": [{"results": [{"ruleId": "A"}, {"ruleId": "B"}]}]}


def auditor(output: str, status: int) -> list[str]:
    """A command that prints OUTPUT and exits with STATUS, like an auditor."""
    return [sys.executable, "-c", f"import sys; print({output!r}); sys.exit({status})"]


def test_findings_counts_every_run() -> None:
    document = {"runs": [{"results": [{}, {}]}, {"results": [{}]}, {"tool": {}}]}
    assert sarif.findings(document) == 3


@pytest.mark.parametrize("document", [{}, [], {"runs": None}])
def test_findings_rejects_what_is_not_sarif(document: object) -> None:
    with pytest.raises(ValueError):
        sarif.findings(document)


@pytest.mark.parametrize("status", [0, 1])
def test_a_report_succeeds_with_or_without_findings(tmp_path: Path, status: int) -> None:
    output = tmp_path / "reports" / "x.sarif"
    assert sarif.main([str(output), "--", *auditor(json.dumps(REPORT), status)]) == 0
    assert json.loads(output.read_text()) == REPORT


def test_an_auditor_failure_fails(tmp_path: Path) -> None:
    output = tmp_path / "x.sarif"
    with pytest.raises(SystemExit, match="exit status 3"):
        sarif.main([str(output), "--", *auditor(json.dumps(REPORT), 3)])
    assert not output.exists()


def test_output_that_is_not_sarif_fails(tmp_path: Path) -> None:
    output = tmp_path / "x.sarif"
    with pytest.raises(SystemExit):
        sarif.main([str(output), "--", *auditor("rate limited", 1)])
    assert not output.exists()


PNPM = """packages:

  '@types/node@26.6.11':
    resolution: {integrity: sha512-x}

  lodash@4.17.20:
    resolution: {integrity: sha512-y}

  vue@3.5.0(typescript@6.0.0):
    resolution: {integrity: sha512-z}
"""

TOML_LOCK = """[[package]]
name = "pytest"
version = "9.2.0"

[[package]]
name = "requests"
version = "2.25.0"
"""

GO_MOD = """module example.com/cli

require golang.org/x/net v0.1.0

require (
\tgithub.com/x/y v1.2.3
\tgolang.org/x/text v0.3.0 // indirect
)
"""


@pytest.mark.parametrize(
    ("path", "text", "name", "version", "line"),
    [
        ("pnpm-lock.yaml", PNPM, "@types/node", "26.6.11", 3),
        ("pnpm-lock.yaml", PNPM, "lodash", "4.17.20", 6),
        ("pnpm-lock.yaml", PNPM, "vue", "3.5.0", 9),
        ("uv.lock", TOML_LOCK, "requests", "2.25.0", 7),
        ("apps/rs/Cargo.lock", TOML_LOCK, "pytest", "9.2.0", 3),
        ("apps/go-cli/go.mod", GO_MOD, "golang.org/x/net", "0.1.0", 3),
        ("apps/go-cli/go.mod", GO_MOD, "golang.org/x/text", "0.3.0", 7),
    ],
)
def test_version_line_finds_the_pin(
    path: str, text: str, name: str, version: str, line: int
) -> None:
    assert sarif.version_line(path, text, name, version) == line


@pytest.mark.parametrize(
    ("path", "text", "name", "version"),
    [
        ("pnpm-lock.yaml", PNPM, "lodash", "4.17.2"),  # a prefix of the pinned version
        ("pnpm-lock.yaml", PNPM, "dash", "4.17.20"),  # a suffix of the pinned name
        ("uv.lock", TOML_LOCK, "requests", "9.2.0"),  # another package's version
        ("apps/go-cli/go.mod", GO_MOD, "golang.org/x/text", "0.3"),
        ("package-lock.json", PNPM, "lodash", "4.17.20"),  # a format it does not know
    ],
)
def test_version_line_finds_nothing_else(path: str, text: str, name: str, version: str) -> None:
    assert sarif.version_line(path, text, name, version) is None


def osv_result(message: str, uri: str) -> dict:
    """A finding as osv-scanner prints it: an absolute URI and no region."""
    return {
        "message": {"text": message},
        "locations": [{"physicalLocation": {"artifactLocation": {"uri": uri}}}],
    }


def test_locate_gives_package_findings_their_line(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text(TOML_LOCK)
    found = osv_result(
        "Package 'requests@2.25.0' is vulnerable to 'GHSA-x'.", f"file://{tmp_path}/uv.lock"
    )
    missing = osv_result(
        "Package 'flask@1.0' is vulnerable to 'GHSA-y'.", f"file://{tmp_path}/uv.lock"
    )
    gone = osv_result(
        "Package 'flask@1.0' is vulnerable to 'GHSA-y'.", f"file://{tmp_path}/Cargo.lock"
    )
    document = {"runs": [{"results": [found, missing, gone]}]}
    sarif.locate(document, tmp_path)
    locations = [r["locations"][0]["physicalLocation"] for r in document["runs"][0]["results"]]
    assert locations == [
        {"artifactLocation": {"uri": "uv.lock"}, "region": {"startLine": 7}},
        {"artifactLocation": {"uri": "uv.lock"}},  # not in the lockfile: stays at line 1
        {"artifactLocation": {"uri": "Cargo.lock"}},  # no such file
    ]


def test_locate_leaves_located_findings_alone(tmp_path: Path) -> None:
    result = osv_result("Package 'x@1' is vulnerable to 'GHSA-z'.", "uv.lock")
    physical = result["locations"][0]["physicalLocation"]
    physical["region"] = {"startLine": 4}
    before = json.dumps(result)
    sarif.locate({"runs": [{"results": [result]}]}, tmp_path)
    assert json.dumps(result) == before


def test_relative_keeps_uris_outside_the_root(tmp_path: Path) -> None:
    assert sarif.relative("file:///elsewhere/uv.lock", tmp_path) == "file:///elsewhere/uv.lock"
    assert sarif.relative(f"file://{tmp_path}/a/go.mod", tmp_path) == "a/go.mod"
