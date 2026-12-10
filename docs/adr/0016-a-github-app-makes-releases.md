# 16. A GitHub App makes releases, with its key in a main-only environment

Date: 2026-12-01

## Status

Accepted, amended by [ADR 32](0032-release-without-a-merge-queue-and-call-github-through-gh.md).

## Context

The release workflow opens pull requests, pushes to release branches and
creates releases. Done with `GITHUB_TOKEN`, its pull requests don't start
CI, so they can never pass required checks, and its tags don't start
other workflows. Its commits are also unsigned.

The repository is public, so the credentials that act for the workflow
must be out of reach of pull requests, including ones from forks.

## Decision

- The release workflow acts as a GitHub App. `actions/create-github-app-token`
  mints a token limited to this repository, with `contents` and
  `pull_requests` write, and revokes it when the job ends.
- The app's client ID (`RELEASE_APP_CLIENT_ID` variable) and private key
  (`RELEASE_APP_PRIVATE_KEY` secret) live in the `release` environment,
  which only `main` may use. Its jobs set `deployment: false`, so it
  records no deployments.
- Jobs that run for pull requests hold no secrets. A dequeued release pull
  request starts a release run on `main` through `workflow_dispatch`,
  rather than refreshing itself.
- Release jobs install their tools fresh rather than restoring a cache,
  so a poisoned cache entry can't reach a published release.

## Consequences

- Release pull requests start CI and can pass required checks, and their
  commits are signed as the app.
- Rulesets can let the app's tags and branches past protections other
  pushes don't get.
- The private key is a long-lived secret held by GitHub. Anyone who can
  run a job on `main` with the `release` environment can act as the app.

## Links

- [docs/CONTRIBUTING.md: Releases](../CONTRIBUTING.md#releases)
- [#52](https://github.com/CallumKerson/monorepo-ci-lab/pull/52): release
  apps through a release pull request with git-cliff
- [#102](https://github.com/CallumKerson/monorepo-ci-lab/pull/102): no
  cache in release jobs
