"""Apply the lab's CodeQL and preview policy to the affected action's outputs."""

import json
import os
import re
from pathlib import Path


def codeql_matrix(languages: list[str]) -> dict[str, list[dict[str, str]]]:
    """Go needs autobuild with the toolset's Go. The other jobs scan without a build."""
    return {
        "include": [
            {"language": language, "build-mode": "autobuild" if language == "go" else "none"}
            for language in languages
        ]
    }


def should_preview(event: str, changed_files: list[str]) -> bool:
    """Only pull requests changing a Deployment's pin need a preview."""
    return event == "pull_request" and any(
        re.fullmatch(r"environments/[^/]+/[^/]+/deployment\.toml", file) for file in changed_files
    )


def main() -> None:
    languages = json.loads(os.environ["LANGUAGES"])
    files = json.loads(os.environ["CHANGED_FILES"])
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as out:
        out.write(f"codeql={json.dumps(codeql_matrix(languages))}\n")
        out.write(f"codeql_any={json.dumps(bool(languages))}\n")
        out.write(f"preview={json.dumps(should_preview(os.environ['GITHUB_EVENT_NAME'], files))}\n")


if __name__ == "__main__":
    main()
