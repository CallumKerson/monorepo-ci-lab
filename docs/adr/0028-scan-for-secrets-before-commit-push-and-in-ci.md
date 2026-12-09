# 28. Scan for secrets before a commit, before a push and in CI

Date: 2026-12-09

## Status

Accepted. Amends [ADR 2](0002-three-tiers-of-checks.md).

## Context

GitHub's push protection blocks a secret only once a push reaches GitHub,
and only for provider secrets: this repository has secret scanning's
non-provider patterns turned off, so a generic password or private key
gets through. By then the secret is already in local history and in any
clone it was pulled into. Nothing checked earlier, and anyone without hk's
hooks installed skips any local check.

betterleaks reads files, staged changes or a range of commits, so one tool
covers every point a secret can enter. It is cheap enough for CI too: a
pull request's few changed files take about 0.2 s, and all 263 tracked
files, when tier 1 checks every file, about 4 s, alongside the other
steps.

## Decision

Run betterleaks through hk in every hook, in the mode that fits it:

- `pre-commit` scans the staged lines, so a secret never gets committed.
- `pre-push` scans every pushed commit, so a secret that a later commit
  removes still fails before it leaves the machine.
- `check`, `fix` and `ci` scan the selected files. In CI that is tier 1's
  changed files (`mise run lint --base <merge base>`), as for the other
  file-local steps.

betterleaks is a lazy tool in `.config/mise/conf.d/lint.toml`, with the
other tools only hk runs ([ADR 11](0011-keep-lint-only-tools-apart.md)).

## Consequences

- A secret fails the commit or the push locally, and a pull request from
  someone without the hooks still fails `ci-ok`.
- CI can only report a secret that is already on GitHub, so a leak it
  catches still needs the secret rotating and the commit dropping.
- The `pre-commit` and `pre-push` scans read git history, not files, so
  they sit outside [ADR 2](0002-three-tiers-of-checks.md)'s tiers: the
  `pre-commit` hook is no longer tier 1 alone, and `pre-push` runs more
  than tier 2 without the tests.
- A false positive needs an allowlist entry with a reason; the tree and
  its history scan clean today, so there is none.

## Links

- [#207](https://github.com/CallumKerson/monorepo-ci-lab/issues/207):
  scan for secrets with betterleaks before commit and push
- [REPORT.md: Before a push](../REPORT.md#before-a-push)
