"""A fake `gh` for tests: put on PATH, it records each call and answers from fixtures.

    gh = fake_gh.install(tmp_path, monkeypatch)
    gh.answer("release", "view", exit=1, stderr="release not found")
    ...
    assert gh.calls == [{"args": ["release", "view", "app-v0.1.0"], "stdin": ""}]

A call gets the answer whose arguments are the longest prefix of its own; a
later answer for the same arguments replaces the earlier one. A call with no
answer fails, naming its arguments.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pytest


@dataclass
class FakeGh:
    directory: Path

    @property
    def answers(self) -> Path:
        return self.directory / "answers.json"

    @property
    def log(self) -> Path:
        return self.directory / "calls.jsonl"

    def answer(self, *args: str, stdout: str = "", stderr: str = "", exit: int = 0) -> None:
        answers = [a for a in json.loads(self.answers.read_text()) if a["args"] != list(args)]
        answers.append({"args": list(args), "stdout": stdout, "stderr": stderr, "exit": exit})
        self.answers.write_text(json.dumps(answers))

    @property
    def calls(self) -> list[dict[str, Any]]:
        """Each call so far: its arguments and what it read from stdin."""
        return [json.loads(line) for line in self.log.read_text().splitlines()]


def install(directory: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGh:
    """Put a fake `gh`, with no answers yet, first on PATH; it keeps its files
    in `directory`."""
    script = directory / "gh"
    script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{Path(__file__).resolve()}" "$@"\n')
    script.chmod(0o755)
    monkeypatch.setenv("FAKE_GH", str(directory))
    monkeypatch.setenv("PATH", f"{directory}{os.pathsep}{os.environ['PATH']}")
    fake = FakeGh(directory)
    fake.answers.write_text("[]")
    fake.log.write_text("")
    return fake


def main() -> None:
    fake = FakeGh(Path(os.environ["FAKE_GH"]))
    args = sys.argv[1:]
    with fake.log.open("a") as log:
        log.write(json.dumps({"args": args, "stdin": sys.stdin.read()}) + "\n")
    answers = json.loads(fake.answers.read_text())
    matches = [a for a in answers if args[: len(a["args"])] == a["args"]]
    if not matches:
        sys.exit(f"fake gh: no answer for {args}")
    answer = max(matches, key=lambda a: len(a["args"]))
    sys.stdout.write(answer["stdout"])
    sys.stderr.write(answer["stderr"])
    sys.exit(answer["exit"])


if __name__ == "__main__":
    main()
