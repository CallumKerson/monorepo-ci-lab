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
