from click.testing import CliRunner
from py_cli import main, run


def test_run_with_both_names() -> None:
    assert run(["Grace", "Hopper"]) == "Hello, Grace Hopper!"


def test_run_with_one_name() -> None:
    assert run(["Grace"]) == "Hello, Grace!"


def test_main_greets_from_the_command_line() -> None:
    result = CliRunner().invoke(main, ["Grace", "Hopper"])
    assert result.exit_code == 0
    assert result.output == "Hello, Grace Hopper!\n"
