"""Delete superseded Actions caches: keep the newest entry per key prefix.

A key's prefix is everything up to and including its last `/`: `go-apps/go-cli/`
in `go-apps/go-cli/<go.sum hash>-<sha>`. Keys without a `/` are left alone.
Only main's caches are pruned: a pull request's are its own. An entry used in
the last day stays, so a pull request based on an older main keeps it; a later
prune deletes it. In Actions, a run whose commit is no longer main's head
deletes nothing, so a re-run can't prune a newer run's entries (ADR 34).

Usage: python3 .github/scripts/prune_caches.py --repo OWNER/REPO [--dry-run]
(needs GH_TOKEN with `actions: write`, or `actions: read` for --dry-run)
"""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta

MAIN = "refs/heads/main"
IN_USE = timedelta(days=1)


def key_prefix(key: str) -> str | None:
    """`go-apps/go-cli/abc-123` -> `go-apps/go-cli/`; None without a `/`."""
    head, slash, _ = key.rpartition("/")
    return head + slash if slash else None


def superseded(caches: Iterable[Mapping], now: datetime) -> list[Mapping]:
    """Every cache but the newest of each key prefix, newest first.

    Caches used in the last day are kept too.
    """
    seen = set()
    stale = []
    newest_first = sorted(caches, key=lambda c: (time(c["createdAt"]), c["id"]), reverse=True)
    for cache in newest_first:
        prefix = key_prefix(cache["key"])
        if prefix is None:
            continue
        if prefix in seen and now - time(cache["lastAccessedAt"]) > IN_USE:
            stale.append(cache)
        seen.add(prefix)
    return stale


def time(stamp: str) -> datetime:
    # The API trims trailing zeros, so stamps can't be compared as strings.
    return datetime.fromisoformat(stamp)


def gh(*args: str) -> subprocess.CompletedProcess:
    # CI forces colour for logs, which would put escape codes in gh's JSON.
    env = {**os.environ, "NO_COLOR": "1", "CLICOLOR_FORCE": "0"}
    return subprocess.run(("gh", *args), capture_output=True, text=True, env=env)


def list_caches(repo: str, ref: str, run: Callable = gh) -> list[dict]:
    fields = "id,key,createdAt,lastAccessedAt,sizeInBytes"
    result = run("cache", "list", "--repo", repo, "--ref", ref, "--limit", "1000", "--json", fields)
    if result.returncode != 0:
        raise SystemExit(f"Listing caches failed: {result.stderr.strip()}")
    return json.loads(result.stdout)


def main_head(repo: str, run: Callable = gh) -> str:
    result = run("api", f"repos/{repo}/commits/main", "--jq", ".sha")
    if result.returncode != 0:
        raise SystemExit(f"Reading main's head failed: {result.stderr.strip()}")
    return result.stdout.strip()


def prune(repo: str, caches: list[dict], dry_run: bool, now: datetime, run: Callable = gh) -> int:
    """Delete the superseded caches; 1 if a deletion failed, else 0.

    A cache another run deleted first counts as deleted.
    """
    failed = 0
    stale = superseded(caches, now)
    for cache in stale:
        print(f"{'Would delete' if dry_run else 'Deleting'} {cache['key']}")
        if dry_run:
            continue
        result = run("cache", "delete", str(cache["id"]), "--repo", repo)
        # Another run may have deleted it first: gh says so, or the API's 404.
        gone = "Could not find a cache" in result.stderr or "HTTP 404" in result.stderr
        if result.returncode != 0 and not gone:
            sys.stderr.write(result.stderr)
            failed = 1
    size = sum(c["sizeInBytes"] for c in stale) / 1e9
    print(f"{len(stale)} of {len(caches)} caches superseded ({size:.2f} GB)")
    return failed


def main(argv: list[str], run: Callable = gh) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    parser.add_argument("--dry-run", action="store_true", help="list what would be deleted")
    args = parser.parse_args(argv)
    if not args.repo:
        parser.error("--repo is required outside GitHub Actions")
    sha = os.environ.get("GITHUB_SHA")
    if sha and sha != main_head(args.repo, run):
        print(f"Skipping: {sha} is no longer main's head, so a newer run prunes")
        return 0
    now = datetime.now(UTC)
    return prune(args.repo, list_caches(args.repo, MAIN, run), args.dry_run, now, run)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
