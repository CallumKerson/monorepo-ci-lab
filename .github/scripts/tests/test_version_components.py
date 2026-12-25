import subprocess
from pathlib import Path

import pytest
import version_components

FILES = {
    "apps/group/VERSION": "0.0.0\n",
    "apps/group/api/Cargo.toml": (
        '[package]\nname = "group-api"\nversion = "0.0.0"\n\n'
        '[dependencies]\nserde = { version = "0.0.0" }\n'
    ),
    "apps/group/web/package.json": (
        '{\n  "name": "@mono/group-web",\n  "version": "0.0.0",\n'
        '  "dependencies": { "x": "0.0.0" }\n}\n'
    ),
    "apps/group/infra/pyproject.toml": (
        '[project]\nname = "group-infra"\nversion = "0.0.0"\n\n[tool.other]\nversion = "0.0.0"\n'
    ),
    "apps/other/package.json": '{\n  "name": "other",\n  "version": "0.0.0"\n}\n',
    "Cargo.lock": (
        '[[package]]\nname = "group-api"\nversion = "0.0.0"\n\n'
        '[[package]]\nname = "serde"\nversion = "0.0.0"\n'
    ),
    "uv.lock": '[[package]]\nname = "group-infra"\nversion = "0.0.0"\nsource = { virtual = "." }\n',
}


@pytest.fixture
def group(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repository with an app group and another app; the group is the cwd."""
    for name, text in FILES.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path / "apps/group")
    monkeypatch.setattr("sys.argv", ["version_components.py", "0.1.0"])
    return tmp_path


def test_every_component_s_manifest_and_lock_entry_gets_the_version(
    group: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    version_components.main()

    for name, text in FILES.items():
        changed = "/group/" in name or name.endswith(".lock")
        # Each file's first version is the package's own; the rest stay.
        after = text.replace('"0.0.0"', '"0.1.0"', 1) if changed else text
        assert (group / name).read_text() == after, name
    assert capsys.readouterr().out == ""  # stdout is the release notes


def test_a_workspace_version_is_refused(group: Path) -> None:
    Path("api/Cargo.toml").write_text('[package]\nname = "group-api"\nversion.workspace = true\n')

    with pytest.raises(SystemExit, match=r"api/Cargo.toml needs its own version field"):
        version_components.main()


def test_a_missing_lock_entry_is_refused(group: Path) -> None:
    (group / "Cargo.lock").write_text("version = 4\n")

    with pytest.raises(SystemExit, match=r"Cargo.lock needs one entry for api/Cargo.toml, not 0"):
        version_components.main()
