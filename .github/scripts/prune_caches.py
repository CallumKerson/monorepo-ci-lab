"""Delete superseded Actions caches: keep the newest entry per key prefix.

A key's prefix is everything up to and including its last `/`: `go-apps/go-cli/`
in `go-apps/go-cli/<go.sum hash>-<sha>`. Keys without a `/` are left alone.
Only main's caches are pruned: a pull request's are its own.

Usage: python3 .github/scripts/prune_caches.py --repo OWNER/REPO [--dry-run]
(needs GH_TOKEN with `actions: write`, or `actions: read` for --dry-run)
"""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime

MAIN = "refs/heads/main"


def key_prefix(key: str) -> str | None:
    """`go-apps/go-cli/abc-123` -> `go-apps/go-cli/`; None without a `/`."""
    head, slash, _ = key.rpartition("/")
    return head + slash if slash else None


def superseded(caches: Iterable[Mapping]) -> list[Mapping]:
    """Every cache but the newest of each key prefix, newest first."""
    seen = set()
    stale = []
    newest_first = sorted(
        caches, key=lambda c: (datetime.fromisoformat(c["createdAt"]), c["id"]), reverse=True
    )
    for cache in newest_first:
        prefix = key_prefix(cache["key"])
        if prefix is None:
            continue
        if prefix in seen:
            stale.append(cache)
        seen.add(prefix)
    return stale


def gh(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(("gh", *args), capture_output=True, text=True)


def list_caches(repo: str, ref: str, run: Callable = gh) -> list[dict]:
    fields = "id,key,createdAt,sizeInBytes"
    result = run("cache", "list", "--repo", repo, "--ref", ref, "--limit", "1000", "--json", fields)
    if result.returncode != 0:
        raise SystemExit(f"Listing caches failed: {result.stderr.strip()}")
    return json.loads(result.stdout)


def prune(repo: str, caches: list[dict], dry_run: bool, run: Callable = gh) -> int:
    """Delete the superseded caches; 1 if a deletion failed, else 0.

    A cache another run deleted first counts as deleted.
    """
    failed = 0
    stale = superseded(caches)
    for cache in stale:
        print(f"{'Would delete' if dry_run else 'Deleting'} {cache['key']}")
        if dry_run:
            continue
        result = run("cache", "delete", str(cache["id"]), "--repo", repo)
        if result.returncode != 0 and "Could not find a cache" not in result.stderr:
            sys.stderr.write(result.stderr)
            failed = 1
    size = sum(c["sizeInBytes"] for c in stale) / 1e9
    print(f"{len(stale)} of {len(caches)} caches superseded ({size:.2f} GB)")
    return failed


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    parser.add_argument("--dry-run", action="store_true", help="list what would be deleted")
    args = parser.parse_args(argv)
    if not args.repo:
        parser.error("--repo is required outside GitHub Actions")
    return prune(args.repo, list_caches(args.repo, MAIN), args.dry_run)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
