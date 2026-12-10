# 5. Share the mise task cache from main only

Date: 2026-11-23

## Status

Accepted, amended by [ADR 36](0036-cache-tasks-per-project-and-preview-only-changed-deployments.md).

## Context

`--affected` decides which projects a change needs, but a selected project
may still have nothing new to check: a dependency changed in a way that
doesn't reach it, or a root config change selected everything. mise's task
artifact cache keys each task on its sources, its config, its tools and
the keys of the tasks it depends on, and restores a passing result when
the key matches.

Sharing that cache between CI runs raises two questions: who may write to
it, and how it stays bounded. A pull request's results are untrusted, and
GitHub Actions cache keys are immutable.

## Decision

- Only pushes to `main`, and the weekly refresh, write the task cache.
  Pull requests restore it with `--task-cache read-only`.
- On `main`, each job uploads the entries it wrote as an artifact, and
  `ci-ok` merges them with the previous cache into one
  `mise-tasks-<sha>-<run>-<attempt>` entry. Entries are content
  addressed, so merging directories merges caches. Every job restores the
  newest entry.
- The cache lives in `.cache/mise-tasks`, inside the workspace, because
  `actions/cache` silently refuses paths with `..`.
- `ci-ok` prunes entries no job on `main` has used in 14 days
  (`mise cache prune`, `MISE_TASK_CACHE_MAX_AGE=14d`). A weekly full run
  on `main` uses every current entry, so entries for projects `main` hasn't
  touched survive.

A remote task cache (`mbx-cache`) was tried locally and deferred. It
matched the local cache's speed, but mise writes to it only from pushes to
a protected branch, and it needs a server.

## Consequences

- An unchanged dependent restores its result in seconds: after a
  `Cargo.lock` change, every Python, TypeScript and Go task was a hit.
- A bad entry can only come from `main`. Tasks must be deterministic: a
  test that reads the clock, the network or undeclared files must not be
  cached.
- The task cache records results, not build state, so it restores nothing
  on a miss. Main's Rust job runs `write-only` so that cargo still builds
  and rust-cache saves a real `target/`
  ([ADR 8](0008-cache-rust-builds-with-rust-cache.md)).
- Cache steps fail silently. After changing a path, check that `main`
  actually saved it.
- If the weekly refresh stops, entries only pull requests use age out, and
  the next pull request that needs them rebuilds them.

## Links

- [REPORT.md: Caching](../REPORT.md#caching),
  [Pruning](../REPORT.md#pruning) and
  [Remote task cache](../REPORT.md#remote-task-cache)
- [#3](https://github.com/CallumKerson/monorepo-ci-lab/pull/3),
  [#5](https://github.com/CallumKerson/monorepo-ci-lab/pull/5): the first
  task cache fixes
- [#33](https://github.com/CallumKerson/monorepo-ci-lab/pull/33): upload
  only the entries each job wrote
- [#37](https://github.com/CallumKerson/monorepo-ci-lab/pull/37),
  [#40](https://github.com/CallumKerson/monorepo-ci-lab/pull/40): prune by
  last use, refresh weekly, save once per run
