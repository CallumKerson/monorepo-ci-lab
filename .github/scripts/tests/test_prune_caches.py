import json
import os
import subprocess
from datetime import UTC, datetime

import prune_caches
import pytest

NOW = datetime(2026, 12, 20, tzinfo=UTC)


def cache(id: int, key: str, created: str, used: str | None = None) -> dict:
    """A cache as `gh cache list --json` prints it, last used when created."""
    return {
        "id": id,
        "key": key,
        "createdAt": created,
        "lastAccessedAt": used or created,
        "sizeInBytes": 1,
    }


def test_a_key_prefix_ends_at_the_last_slash() -> None:
    assert prune_caches.key_prefix("go-apps/go-cli/abc-123") == "go-apps/go-cli/"
    assert prune_caches.key_prefix("mise-v6-cargo/-linux-x64-p1-abc") == "mise-v6-cargo/"
    assert prune_caches.key_prefix("mise-tasks-abc-1-1") is None


def test_keeps_the_newest_cache_of_each_prefix() -> None:
    old = cache(1, "go-apps/go-cli/sum-aaa", "2026-12-09T22:20:53Z")
    new = cache(2, "go-apps/go-cli/sum-bbb", "2026-12-10T06:33:44Z")
    other = cache(3, "go-apps/go-service/sum-aaa", "2026-12-09T22:20:53Z")
    assert prune_caches.superseded([new, old, other], NOW) == [old]


def test_a_prefix_that_starts_another_is_its_own() -> None:
    cargo = cache(1, "mise-v6-cargo/-linux-x64-p1-abc", "2026-12-09T22:00:00Z")
    shop = cache(2, "mise-v6-cargo-custom-node-uv/-linux-x64-p1-abc", "2026-12-10T22:00:00Z")
    assert prune_caches.superseded([cargo, shop], NOW) == []


def test_leaves_keys_without_a_slash() -> None:
    caches = [cache(i, f"mise-tasks-{i}-1-1", f"2026-12-0{i}T00:00:00Z") for i in (1, 2)]
    assert prune_caches.superseded(caches, NOW) == []


def test_compares_times_not_strings() -> None:
    # The API trims trailing zeros, so the older time sorts later as a string.
    older = cache(1, "uv/a", "2026-12-09T22:32:31.59785Z")
    newer = cache(2, "uv/b", "2026-12-09T22:32:31.597851Z")
    assert prune_caches.superseded([older, newer], NOW) == [older]


def test_keeps_a_superseded_cache_used_in_the_last_day() -> None:
    old = cache(1, "uv/a", "2026-12-01T00:00:00Z", used="2026-12-19T01:00:00Z")
    new = cache(2, "uv/b", "2026-12-10T00:00:00Z")
    assert prune_caches.superseded([old, new], NOW) == []


def test_deletes_a_superseded_cache_unused_for_a_day() -> None:
    old = cache(1, "uv/a", "2026-12-01T00:00:00Z", used="2026-12-18T23:00:00Z")
    new = cache(2, "uv/b", "2026-12-10T00:00:00Z")
    assert prune_caches.superseded([old, new], NOW) == [old]


class FakeGh:
    """Records `gh` calls: main's head is `head`, the cache list `caches`,
    and each `cache delete` answers with `stderr`."""

    def __init__(self, stderr: str = "", head: str = "abc", caches: list | None = None) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.stderr = stderr
        self.head = head
        self.caches = caches or []

    def __call__(self, *args: str) -> subprocess.CompletedProcess:
        self.calls.append(args)
        if args[0] == "api":
            return subprocess.CompletedProcess(args, 0, self.head + "\n", "")
        if args[:2] == ("cache", "list"):
            return subprocess.CompletedProcess(args, 0, json.dumps(self.caches), "")
        return subprocess.CompletedProcess(args, 1 if self.stderr else 0, "", self.stderr)


CACHES = [
    cache(1, "uv/a", "2026-12-09T00:00:00Z"),
    cache(2, "uv/b", "2026-12-10T00:00:00Z"),
]


def test_deletes_superseded_caches_by_id() -> None:
    gh = FakeGh()
    assert prune_caches.prune("o/r", CACHES, dry_run=False, now=NOW, run=gh) == 0
    assert gh.calls == [("cache", "delete", "1", "--repo", "o/r")]


def test_a_dry_run_deletes_nothing() -> None:
    gh = FakeGh()
    assert prune_caches.prune("o/r", CACHES, dry_run=True, now=NOW, run=gh) == 0
    assert gh.calls == []


def test_a_cache_already_deleted_is_not_a_failure() -> None:
    gh = FakeGh("X Could not find a cache matching 1 in o/r")
    assert prune_caches.prune("o/r", CACHES, dry_run=False, now=NOW, run=gh) == 0


def test_a_404_means_already_deleted() -> None:
    gh = FakeGh("X Failed to delete cache: HTTP 404: Not Found")
    assert prune_caches.prune("o/r", CACHES, dry_run=False, now=NOW, run=gh) == 0


def test_another_deletion_failure_fails() -> None:
    gh = FakeGh("X Failed to delete cache: HTTP 403: Resource not accessible by integration")
    assert prune_caches.prune("o/r", CACHES, dry_run=False, now=NOW, run=gh) == 1


def test_a_run_behind_main_deletes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_SHA", "old")
    gh = FakeGh(head="new", caches=CACHES)
    assert prune_caches.main(["--repo", "o/r"], run=gh) == 0
    assert gh.calls == [("api", "repos/o/r/commits/main", "--jq", ".sha")]


def test_a_run_at_mains_head_prunes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_SHA", "new")
    gh = FakeGh(head="new", caches=CACHES)
    assert prune_caches.main(["--repo", "o/r"], run=gh) == 0
    assert gh.calls[-1] == ("cache", "delete", "1", "--repo", "o/r")


def test_gh_output_has_no_colour_when_ci_forces_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    fake = tmp_path / "gh"
    fake.write_text('#!/bin/sh\necho "$NO_COLOR $CLICOLOR_FORCE"\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("CLICOLOR_FORCE", "1")
    assert prune_caches.gh("cache", "list").stdout == "1 0\n"
