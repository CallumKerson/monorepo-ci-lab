# 30. Lock every tool in one root lock file

Date: 2026-12-09

## Status

Accepted. Amends
[ADR 17](0017-pin-every-dependency-and-bump-with-renovate.md).

## Context

[ADR 17](0017-pin-every-dependency-and-bump-with-renovate.md) pins every
tool's version, but not what that version downloads: without a
`mise.lock`, each install resolves URLs and checksums afresh. mise lock
files waited on Renovate, which couldn't keep them current for this
layout (#181). Every project includes a `toolsets/*.toml`, so a toolset
bump has to refresh the lock that covers the including projects
(renovatebot/renovate#48566), and Renovate didn't read a monorepo root
lock file (renovatebot/renovate#48626). Both shipped in Renovate 45.24.0.

mise can keep one lock file per project or, with
`[monorepo] lockfile = true`, one at the root for every project's tools.
The root file becomes mise's default for monorepos from 2027.6.0. As a
file outside every project, it would select every project
([ADR 13](0013-files-outside-every-project-select-everything.md)): in a
scratch run, a tombi bump that should select none selected all 24.

## Decision

- Set `[monorepo] lockfile = true`, so `.config/mise.lock` locks every
  project's tools, including the lazy lint tools and task-level tools,
  for every platform mise supports.
- Put `.config/mise.lock` in `affected_ignore`. The toolset or config
  that changes a version still selects the projects that use it, so a
  lock-only change, such as a checksum refresh, selects none (scenario
  32).
- CI installs with `MISE_LOCKED=1`: a tool the lock doesn't record fails
  its job instead of resolving.
- hk's `mise_lock` step checks the lock whenever a mise config changes,
  for linux-x64 and macos-arm64 only: some tools publish no binary for
  every platform `mise lock` writes, so a check of them all fails. In
  pre-commit it runs `mise lock` and stages the result; in CI's lint
  job it fails a stale lock.

## Consequences

- A tool change needs the refreshed lock in the same pull request. The
  pre-commit hook adds it, needing network access to verify the new
  downloads; Renovate does this for its bumps. A commit that skips the
  hook fails CI's lint job.
- Every install, locally and in CI, downloads the URLs and checksums
  the lock records, so a replaced release asset fails the install rather
  than slipping in. `MISE_LOCKED` adds only that CI never resolves a
  tool the lock leaves out.
- Renovate reads the root config only when it trusts it, which
  renovatebot/renovate#48626 ties to `mise` being an allowed command. If
  the hosted app doesn't, its toolset bumps leave the root lock stale and `MISE_LOCKED` fails them.

## Links

- [#181](https://github.com/CallumKerson/monorepo-ci-lab/issues/181):
  adopt mise lock files once Renovate supports them
- [renovatebot/renovate#48566](https://github.com/renovatebot/renovate/pull/48566):
  refresh the lock of configs that include a bumped file
- [renovatebot/renovate#48626](https://github.com/renovatebot/renovate/pull/48626):
  use monorepo root lock files
