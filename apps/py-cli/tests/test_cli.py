from py_cli import run


def test_run_with_both_names() -> None:
    assert run(["Grace", "Hopper"]) == "Hello, Grace Hopper!"


def test_run_with_one_name() -> None:
    assert run(["Grace"]) == "Hello, Grace!"
