# 1. Select what CI checks with mise's `--affected`

Date: 2026-11-23

## Status

Accepted.

## Context

The lab exists to find the fastest pull request CI for a polyglot monorepo
that still catches every real breakage. The sample repository has Python
(uv), TypeScript (pnpm), Go (`go.work`) and Rust (Cargo) projects, with
shared libraries in `libs/` and apps on top of them. Fast never outranks
correct: a pipeline that skips a check it should have run has failed,
however quick it is.

Tooling was fixed at mise for tools and tasks and hk for linting and git
hooks, so two ways of choosing which projects a change needs were
compared:

- **hk's `workspace_indicator`** runs a step once per workspace that
  contains a changed file. It knows nothing about the projects that depend
  on that workspace.
- **mise's monorepo mode** (`monorepo_root`, `[monorepo] config_roots`)
  builds a project graph from the workspace manifests, and
  `mise run --affected` selects the changed projects plus every project
  that depends on them, transitively.

The scenarios ([ADR 3](0003-prove-every-shortcut-with-a-scenario.md))
measured both. `--affected` selected exactly the expected projects in all
17 scenarios, or, for one lockfile change, a wider set that is still safe,
and caught every breaking mutation. `workspace_indicator` missed 6 of 11
mutations: every break that only a dependent project can see.

## Decision

CI chooses project-level work with mise's monorepo mode:
`mise run --affected test`, from the merge base of the pull request to its
head. Every project has a `test` task, which depends on its type checks and
lint, so selecting a project's `test` selects all of its checks.

A push to `main` runs everything.

## Consequences

- A change to a library reruns every project that uses it, in any
  language, as long as mise can see the edge.
- mise only sees edges that the workspace manifests declare. Anything else
  has to be declared by hand
  ([ADR 4](0004-declare-edges-mise-cannot-infer.md)).
- `--affected`, the task cache, input groups and `[deps]` providers are
  experimental mise features, so flags and output can change. The planner
  reads `--affected-json`, and its tests pin the format it expects.
- The lab's gaps became upstream mise changes (#151, #174): include-aware
  selection, `affected_ignore`, per-language root manifests, lockfile
  narrowing, Go edges from `go.mod` and task closures in `--affected-json`.
  The workarounds they replaced were removed in #152.
- The `workspace_indicator` variant was removed once the comparison was
  done (#19). Its results stay in `docs/results/`.

## Links

- [REPORT.md: Correctness](../REPORT.md#correctness) and
  [Comparisons](../REPORT.md#comparisons)
- [26f7bba](https://github.com/CallumKerson/monorepo-ci-lab/commit/26f7bba):
  the sample monorepo; [beaa055](https://github.com/CallumKerson/monorepo-ci-lab/commit/beaa055):
  the first CI planner
- [#19](https://github.com/CallumKerson/monorepo-ci-lab/pull/19): drop the
  `workspace_indicator` experiment
- [#151](https://github.com/CallumKerson/monorepo-ci-lab/issues/151),
  [#152](https://github.com/CallumKerson/monorepo-ci-lab/pull/152): adopt
  the upstream mise changes
