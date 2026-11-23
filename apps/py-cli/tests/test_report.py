from py_cli.report import report

GOOD = (
    "date,description,amount\n"
    "2026-01-01,Salary,1000\n"
    "2026-01-02,Tesco,-250.5\n"
    "2026-01-03,Rent,-500\n"
)


def test_report_summarises() -> None:
    text, code = report(GOOD)
    assert code == 0
    assert text.splitlines()[0] == "Balance: £249.50"
    assert "  groceries           -£250.50" in text
    assert "Largest: Rent (-£500.00)" in text
    assert text.endswith("Saved: 25.0%")


def test_report_flags_bad_lines() -> None:
    text, code = report(GOOD + "oops,x,1\n")
    assert code == 1
    assert text.splitlines()[-1].startswith("line 5:")
