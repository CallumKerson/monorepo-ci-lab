# 3. Prove every shortcut with a mutation scenario

Date: 2026-11-23

## Status

Accepted, amended by [ADR 26](0026-run-the-scenarios-locally-not-in-ci.md).

## Context

Every way of doing less work in CI is a way of skipping a check that might
have failed. Reading the docs of mise and hk isn't enough to know which
skips are safe: several of the lab's fixes came from behaviour the docs
didn't describe, and four cache bugs failed silently on GitHub.

## Decision

Every shortcut is backed by a scenario in `scripts/scenarios.py`. A
scenario makes a change in a fresh clone and runs the pipeline as CI
would:

- A **harmless** change must pass and select exactly the expected
  projects. A wrong selection fails the run.
- A **breaking** mutation, one that only the selected projects' checks can
  see, must fail.

The Scenarios workflow runs each scenario as its own job on every pull
request and push to `main`. It is separate from `ci.yaml`, which is the
pipeline the lab models; the scenarios are this repository's tests of it.
Timings in the report come from local runs, since one cold run on a shared
runner says little.

## Consequences

- A new edge, ignore rule, cache or selection change comes with a scenario
  that proves it, as [ADR 4](0004-declare-edges-mise-cannot-infer.md) and
  `docs/CONTRIBUTING.md` require.
- Scenarios fall out of date as the code they mutate changes, and the
  workflow catches that on the pull request that breaks them.
- The workflow isn't a required check yet.
- Scenario fixtures must survive formatters and hooks: a global typos fix
  once corrected the docs mutation's misspelling, so the fixture now
  builds the word at run time.

## Links

- [REPORT.md: Correctness](../REPORT.md#correctness) and
  [What had to change](../REPORT.md#what-had-to-change)
- [12a1a01](https://github.com/CallumKerson/monorepo-ci-lab/commit/12a1a01):
  the scenario mutation harness
- [#179](https://github.com/CallumKerson/monorepo-ci-lab/pull/179): run
  the scenarios on GitHub Actions
