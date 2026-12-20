# 7. One CI job per affected project

Date: 2026-11-24

## Status

Accepted, amended by [ADR 40](0040-plan-ci-with-the-affected-action.md).

## Context

The first pipeline grouped tier-2 work by ecosystem: one job for the
Python projects, one for Rust and so on, or a single `all` job for a small
pull request. A pull request's checks then read as ecosystem groups, which
say little about what changed, and the cache handling had to follow the
grouping, which caused its own bugs (#3). Passing ecosystem lists between
jobs also left many skipped steps in each run.

## Decision

The planner (`.github/scripts/ci_plan.py`) returns one matrix entry per
affected project's `test` task, and each job is named after the project's
directory (`apps/py-cli`, `libs/rs-core`). Each job runs that one task,
which installs that project's tools and runs its checks and those of the
projects it depends on.

When one selected task already runs another, as an app group's `test`
runs its components', the planner drops the inner one, so the group gets
one job.

Cache steps live in local composite actions (`restore-caches`,
`save-caches`, `save-task-cache`), so the workflow passes only a project
and its ecosystems.

## Consequences

- A pull request's checks list the projects it touches.
- It was no slower at this size: 33–43 s per pull request against 34–45 s
  for the ecosystem jobs, and per-project jobs get relatively cheaper as
  checks grow, since their start-up runs in parallel.
- A library shared by several selected projects is checked in each of
  their jobs. Those are task cache hits unless the library changed.
- More jobs means more runner start-ups, which costs minutes on a private
  repository.
- Only `ci-ok` is required
  ([ADR 12](0012-ci-ok-is-the-only-required-check.md)), so job names can
  change without touching branch protection.

## Links

- [REPORT.md: One job per project](../REPORT.md#one-job-per-project) and
  [Comparisons](../REPORT.md#comparisons)
- [#18](https://github.com/CallumKerson/monorepo-ci-lab/pull/18): run one
  job per affected project, with local cache actions
