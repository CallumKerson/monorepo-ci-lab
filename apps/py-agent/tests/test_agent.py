from py_agent import reverse, run_tools, shout


def test_runs_tools_in_order() -> None:
    assert run_tools([shout, reverse], "abc") == ["ABC", "CBA"]


def test_empty_tools() -> None:
    assert run_tools([], "abc") == []
