# 34. Keep one cache entry per key prefix on main

Date: 2026-12-10

## Status

Accepted. Amends [ADR 8](0008-cache-rust-builds-with-rust-cache.md) and
[ADR 19](0019-audit-through-hk-and-report-to-code-scanning.md).
Amended by [ADR 36](0036-cache-tasks-per-project-and-preview-only-changed-deployments.md).

## Context

GitHub gives a repository 10 GB of Actions caches and evicts the least
recently used entries beyond it. The lab's caches had reached 10.9 GB,
so an evicted Rust `target/` or Go build cache could leave the next pull
request compiling cold. Most of it was superseded entries: a tool cache's
key includes the mise config's hash, a Go key the commit, and a rust-cache
key the toolchain and lockfile, so every bump or push on main wrote a new
entry and left the old ones until GitHub evicted them. The lint job and
the three audit jobs also cached nearly the same linters four times.

Deleting superseded entries needs a way to tell which entries supersede
each other without the pruning knowing any project or ecosystem
([ADR 24](0024-shared-tooling-works-by-convention.md)). A plain prefix
match can't: `mise-v6-cargo` starts `mise-v6-cargo-custom-node-uv`.

## Decision

On main, keep one live entry per key prefix:

- **A key's prefix ends in `/`.** It is everything up to the key's last
  `/`: `mise-v6-cargo/`, `go-apps/go-cli/`, `v3-rust-apps/rs-cli/`. A key
  without a `/` is never pruned.
- **Each prefix has exactly one variant.** Everything after the prefix
  changes only when the cached contents do. A job that reuses a prefix
  with a different variant (another OS, architecture or `MISE_ENV`) has
  its entry deleted on every run, as a newer entry of another job
  supersedes it, so it needs a prefix of its own.
- **Pruning runs only on main, after every job that saves.** A
  `prune-caches` job in each workflow that saves needs every saving job,
  because mise-action and rust-cache save in post steps, after anything
  else in the job. `.github/scripts/prune_caches.py` deletes all but the
  newest of main's entries under each prefix. Pull requests don't save.
- **Entries used in the last day stay.** A pull request based on an older
  main still restores the entry its config or `go.sum` matches; a later
  prune deletes it once nothing has used it for a day.
- **A stale re-run skips.** The script deletes nothing when `GITHUB_SHA`
  isn't main's current head, so re-running an older run can't prune the
  current entries.

Jobs that install the same tools share a prefix: Audit's three jobs save
`mise-v6-lint/` with every linter and their own tools, and CI's lint job
only restores it. The `custom:` test jobs save `mise-v6-custom/`, and the
planner, release, deploy and preview jobs only restore it.

## Consequences

- The caches hold about 2.2 GB, one entry per prefix, well under the
  limit: a new ecosystem mix adds one tool cache, and a new Rust or Go
  project one build cache.
- Go keys keep the commit: main saves a fresh build and test cache on
  every push and prunes the older one, so unchanged packages stay test
  cache hits on pull requests.
- An open pull request not rebased after a tool, `go.sum` or rustc bump
  goes cold once its old entry has gone unused for a day.
- Only the `prune-caches` jobs get `actions: write`, and only on main.

## Links

- [REPORT.md: Cache budget](../REPORT.md#cache-budget)
- [#275](https://github.com/CallumKerson/monorepo-ci-lab/issues/275):
  keep Actions caches under the 10 GB limit
- [#281](https://github.com/CallumKerson/monorepo-ci-lab/pull/281): one
  cache entry per key prefix on main
