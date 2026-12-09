# 2. Three tiers of checks

Date: 2026-11-23

## Status

Accepted, amended by [ADR 28](0028-scan-for-secrets-before-commit-push-and-in-ci.md)
and [ADR 31](0031-leave-python-syntax-checks-to-ruff.md).

## Context

The checks a pull request needs differ in what they read. A formatter or
spelling check reads one file at a time. A type checker, a type-aware
linter or a test suite reads a whole project and the projects it depends
on. Selecting both kinds the same way either runs file-local checks over
whole projects, or misses project-level breaks in files the change didn't
touch.

## Decision

Checks are split into three tiers, each with its own way of choosing what
to run:

| Tier | Runs | Selected by |
| --- | --- | --- |
| 1. File-local | Formatters, spelling, Markdown, TOML, YAML and workflow lint, ruff, oxfmt, syntax-only oxlint | hk's `ci` hook on the changed files: `mise run lint --base <merge base>` |
| 2. Project-level | Type checks, type-aware lint, clippy, golangci-lint, tests | `mise run --affected test` ([ADR 1](0001-select-projects-with-mise-affected.md)) |
| 3. Within a project | Go's test cache, mise's task cache | Content hashes |

hk runs through mise tasks (`mise run lint`, `mise run fmt`), and the
steps CI runs are listed in `.config/hk.pkl`, not in the workflow. Tier 1
installs no language toolchain. gofmt and rustfmt need theirs, so they run
in each Go and Rust project's lint task instead.

Locally, hk's `pre-commit` hook runs tier 1, and its `pre-push` hook runs
tier 2 without the tests for the affected projects
(`mise run --affected typecheck ::: lint`), so type errors show up before
CI does.

## Consequences

- A docs-only change runs tier 1 alone, in about a second, and selects no
  tier-2 work.
- One `ci` hook serves CI, the scenarios and local runs, so they can't
  drift apart.
- A new linter goes in `hk.pkl` if it reads files one at a time, or in a
  project's task template if it needs the project.
- Within-project narrowing beyond caches was measured and not adopted:
  `vitest --changed` was no faster and follows only imports, and nextest's
  `rdeps()` is an option once the Rust workspace grows.
- The pre-push hook checks `HEAD`, and on a machine without the
  toolchains, the first push downloads them.

## Links

- [REPORT.md: How the pipeline works](../REPORT.md#how-the-pipeline-works)
  and [Before a push](../REPORT.md#before-a-push)
- [#17](https://github.com/CallumKerson/monorepo-ci-lab/pull/17): run hk
  through mise tasks, with CI's steps in `hk.pkl`
- [#180](https://github.com/CallumKerson/monorepo-ci-lab/pull/180): check
  affected projects' types and lints before a push
