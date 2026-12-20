import ci_metadata
import pytest


def test_codeql_matrix_uses_autobuild_only_for_go() -> None:
    assert ci_metadata.codeql_matrix(
        ["actions", "go", "javascript-typescript", "python", "rust"]
    ) == {
        "include": [
            {"language": "actions", "build-mode": "none"},
            {"language": "go", "build-mode": "autobuild"},
            {"language": "javascript-typescript", "build-mode": "none"},
            {"language": "python", "build-mode": "none"},
            {"language": "rust", "build-mode": "none"},
        ]
    }
    assert ci_metadata.codeql_matrix([]) == {"include": []}


@pytest.mark.parametrize(
    ("event", "changed_files", "expected"),
    [
        ("pull_request", ["README.md", "environments/staging/shop/deployment.toml"], True),
        ("push", ["environments/staging/shop/deployment.toml"], False),
        ("pull_request", ["environments/staging/shop/fnox.toml"], False),
        ("pull_request", ["environments/staging/deployment.toml"], False),
        ("pull_request", ["examples/environments/staging/shop/deployment.toml"], False),
    ],
)
def test_only_pull_requests_changing_a_deployment_need_a_preview(
    event: str, changed_files: list[str], expected: bool
) -> None:
    assert ci_metadata.should_preview(event, changed_files) == expected
